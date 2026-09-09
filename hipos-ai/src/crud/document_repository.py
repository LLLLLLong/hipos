"""DocumentRepository —— 文件存本地，元数据 + 提取文本存 DB。

上传/重索引/更新只负责落库并立即返回，RAG 索引在后台异步执行并逐批上报进度。
"""

import asyncio
import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.codegen import generate_biz_code
from src.core.upload_config import (
    ALLOWED_UPLOAD_EXT,
    MAX_UPLOAD_SIZE,
    UPLOAD_DIR,
    validate_upload,
)
from src.infra.database import AsyncSessionLocal
from src.models.document import Document
from src.models.document_chunk import DocumentChunk
from src.models.user import User
from src.rag.file_utils import extract_text, fix_filename, fmt_size, safe_filename
from src.rag.loader import Document as RagDocument
from src.rag.loader import load_url
from src.rag.pipeline import INDEX_LOCK, get_rag

logger = logging.getLogger(__name__)

# 后台索引进度任务：get_rag() 是全局单例，并发 add 有竞态，用全局锁串行化
# （锁定义在 pipeline.INDEX_LOCK，与 RAG API 同步索引共用）
_INDEX_TASKS: set[asyncio.Task[Any]] = set()  # 保存引用，防止任务被垃圾回收


async def _resolve_user(db: AsyncSession, user: User | None) -> uuid.UUID:
    """从可选用户对象中解析出用户 ID，未登录时抛出异常。

    Args:
        db: 异步数据库会话。
        user: 当前用户对象，可以为 None。

    Returns:
        用户 UUID。

    Raises:
        RuntimeError: 用户未登录时抛出。
    """
    if user:
        return user.id
    raise RuntimeError("请先登录")


async def _remove_rag(doc_id: str) -> None:
    """从 RAG 向量库中删除指定文档的索引（按 doc_id 键），失败只记日志不抛异常。

    Args:
        doc_id: 文档 UUID（RAG 索引唯一键）。
    """
    try:
        await get_rag().delete_document_by_doc_id(doc_id)
    except Exception:
        logger.warning("RAG 清理失败: %s", doc_id)


async def _delete_chunks(db: AsyncSession, doc_ids: list[uuid.UUID]) -> None:
    """删除指定文档的所有切片 + 向量（repository 显式清理，不依赖 DB 外键 CASCADE）。"""
    await db.execute(
        delete(DocumentChunk)
        .where(DocumentChunk.doc_id.in_(doc_ids))
        .execution_options(synchronize_session=False)
    )


def _chunk_writer(db: AsyncSession, doc: Document, doc_id: uuid.UUID
                  ) -> Callable[[int, int, list[RagDocument], list[list[float]]],
                                Awaitable[None]]:
    """构造 document_chunks 落库回调（后台任务与同步索引共用）。

    首帧 (total,0,[],[]) 清旧切片并复位进度；每批批量插入切片 + 向量并更新进度计数。
    只写 DB 不 commit，由调用方负责。
    """
    async def _write(total: int, indexed: int, batch_chunks: list[RagDocument],
                     batch_vectors: list[list[float]]) -> None:
        """单批切片落库：空批=首帧，清旧切片并复位进度；否则批量插入切片+向量。"""
        if not batch_chunks:
            doc.chunks_total = total
            doc.chunks_indexed = 0
            await _delete_chunks(db, [doc_id])
            return
        snapshot_size = doc.chunk_size or 512
        snapshot_overlap = doc.chunk_overlap if doc.chunk_overlap is not None else 64
        base = indexed - len(batch_chunks)
        db.add_all([
            DocumentChunk(
                doc_id=doc_id,
                chunk_index=int(c.metadata.get("chunk_index", base + i)),
                content=c.page_content,
                embedding=json.dumps(v),
                chunk_size=snapshot_size,
                chunk_overlap=snapshot_overlap,
            )
            for i, (c, v) in enumerate(zip(batch_chunks, batch_vectors, strict=False))
        ])
        doc.chunks_total = total
        doc.chunks_indexed = indexed
    return _write


def _make_doc(user_id: uuid.UUID, filename: str, file_type: str, content: str,
              file_size: int, file_path: str = "", error_msg: str = "",
              collection_id: uuid.UUID | None = None, chunk_size: int = 512,
              chunk_overlap: int = 64) -> Document:
    """创建 Document 实例 —— 状态 processing，索引进度由后台任务更新。

    Args:
        user_id: 上传用户的 UUID。
        filename: 原始文件名。
        file_type: 文件类型（不含点号的后缀名）。
        content: 从文件中提取的文本内容。
        file_size: 文件大小（字节）。
        file_path: 存储路径（默认为空）。
        error_msg: 错误信息（默认为空）。
        collection_id: 归属集合 UUID（空=未分组）。
        chunk_size: 切块大小（字符），默认 512。
        chunk_overlap: 相邻分块重叠（字符），默认 64。

    Returns:
        构造好的 Document 实例（未持久化）。
    """
    code = generate_biz_code("DOC")
    return Document(user_id=user_id, code=code, filename=filename, file_type=file_type,
                    content=content, file_size=file_size, file_path=file_path,
                    status="processing",
                    error_message=error_msg or "",
                    collection_id=collection_id,
                    chunk_size=chunk_size, chunk_overlap=chunk_overlap)


def _schedule_index(doc_id: uuid.UUID, filename: str, content: str,
                    chunk_size: int | None, chunk_overlap: int | None) -> None:
    """调度后台索引任务并立即返回，不阻塞请求。

    保存任务引用至模块级 set（防 GC），任务完成后自动移除。
    """
    task = asyncio.create_task(
        _run_index_job(doc_id, filename, content, chunk_size, chunk_overlap)
    )
    _INDEX_TASKS.add(task)
    task.add_done_callback(_INDEX_TASKS.discard)


async def _run_index_job(doc_id: uuid.UUID, filename: str, content: str,
                         chunk_size: int | None, chunk_overlap: int | None) -> None:
    """后台索引任务 —— 独立 session + 全局锁串行化，逐批上报进度。

    content 为空时直接置 error（文本提取失败），不索引。
    成功置 indexed，失败置 error（固定消息，详情记日志）。
    """
    async with AsyncSessionLocal() as db:
        doc = await db.get(Document, doc_id)
        if not doc or doc.is_deleted:
            return
        if not content:
            doc.status = "error"
            doc.error_message = "文本提取失败"
            await db.commit()
            return

        async with INDEX_LOCK:
            doc.status = "processing"
            doc.chunks_total = 0
            doc.chunks_indexed = 0
            doc.error_message = None
            await db.commit()

            async def progress_cb(total: int, indexed: int,
                                  batch_chunks: list[RagDocument],
                                  batch_vectors: list[list[float]]) -> None:
                """索引进度回调 —— refresh 复查 is_deleted 后落库 + commit。"""
                # 每批先 refresh 复查 is_deleted，再写 document_chunks
                await db.refresh(doc)
                if doc.is_deleted:
                    raise RuntimeError("文档已删除，中止索引进度")
                await _chunk_writer(db, doc, doc_id)(
                    total, indexed, batch_chunks, batch_vectors)
                await db.commit()

            try:
                await get_rag().index_document_text_with_progress(
                    content, filename=filename,
                    chunk_size=chunk_size, chunk_overlap=chunk_overlap,
                    progress_cb=progress_cb,
                    doc_id=str(doc_id),
                    db=db, user_id=doc.user_id,
                )
            except Exception:
                logger.exception("后台索引失败: doc_id=%s", doc_id)
                doc.status = "error"
                doc.error_message = "RAG 索引失败"
                await db.commit()
                return

            doc.status = "indexed"
            doc.error_message = None
            await db.commit()


class DocumentRepository:
    """文档数据访问层 —— 文件存本地，元数据 + 提取文本落库，调度后台 RAG 索引。"""

    def __init__(self, db: AsyncSession):
        """初始化文档仓库。

        Args:
            db: 异步数据库会话。
        """
        self.db = db

    async def list_all(self, keyword: str = "", file_type: str | None = None,
                       collection_id: uuid.UUID | None = None,
                       sort_by: str = "created_at", sort_order: str = "desc",
                       page: int = 1, page_size: int = 20) -> tuple[list[Document], int]:
        """分页查询文档列表，支持关键词搜索、类型/集合筛选和排序。

        Args:
            keyword: 文件名模糊搜索关键词。
            file_type: 按文件类型筛选。
            collection_id: 按集合筛选（None=全部）。
            sort_by: 排序字段名。
            sort_order: 排序方向，"asc" 或 "desc"。
            page: 页码（从 1 开始）。
            page_size: 每页条数。

        Returns:
            (文档列表, 总数) 的元组。
        """
        stmt = select(Document).where(Document.is_deleted.is_(False))
        if keyword:
            stmt = stmt.where(Document.filename.ilike(f"%{keyword}%"))
        if file_type:
            stmt = stmt.where(Document.file_type == file_type)
        if collection_id is not None:
            stmt = stmt.where(Document.collection_id == collection_id)
        col = getattr(Document, sort_by, Document.created_at)
        stmt = stmt.order_by(col.desc() if sort_order == "desc" else col.asc())
        total = (await self.db.execute(
            select(func.count()).select_from(stmt.subquery())
        )).scalar() or 0
        docs = list((await self.db.execute(
            stmt.offset((page - 1) * page_size).limit(page_size)
        )).scalars().all())
        return docs, total

    async def get_by_id(self, doc_id: uuid.UUID) -> Document | None:
        """按 ID 获取单个文档（含已删除）。

        Args:
            doc_id: 文档 UUID。

        Returns:
            Document 实例，不存在返回 None。
        """
        return await self.db.get(Document, doc_id)

    async def _get_active_doc(self, doc_id: uuid.UUID) -> Document | None:
        """获取未删除的文档，不存在或已删除返回 None。"""
        doc = await self.db.get(Document, doc_id)
        if not doc or doc.is_deleted:
            return None
        return doc

    async def _reset_and_schedule(self, doc: Document) -> Document:
        """置 processing + 清错误 → 调度后台重建索引 → 返回。"""
        doc.status = "processing"
        doc.error_message = None
        await self.db.flush()
        _schedule_index(doc.id, doc.filename, doc.content or "", doc.chunk_size, doc.chunk_overlap)
        return doc

    async def list_sources_by_collection(self, collection_id: uuid.UUID) -> list[str]:
        """查询集合内所有未删除文档的文件名 —— 用于 RAG 检索按集合过滤。

        Args:
            collection_id: 集合 UUID。

        Returns:
            该集合下文档文件名列表（用于匹配 RAG metadata.source）。
        """
        return await self.list_sources_by_collections([collection_id])

    async def list_sources_by_collections(self, collection_ids: list[uuid.UUID]) -> list[str]:
        """批量查询多个集合内未删除文档的文件名 —— 供外部主体白名单并集一次取回。

        Args:
            collection_ids: 集合 UUID 列表。

        Returns:
            这些集合下文档文件名去重列表（用于匹配 RAG metadata.source）。
        """
        if not collection_ids:
            return []
        r = await self.db.execute(
            select(Document.filename)
            .where(
                Document.collection_id.in_(collection_ids),
                Document.is_deleted.is_(False),
            )
        )
        names = [name for name in r.scalars().all() if name]
        return list(dict.fromkeys(names))

    async def get_stats(self) -> dict[str, Any]:
        """获取文档统计信息：总数、已索引数、总大小、各类型数量。

        Returns:
            包含 total/indexed/total_size_bytes/total_size_label/by_type 的字典。
        """
        active = select(func.count(Document.id)).where(Document.is_deleted.is_(False))
        total = (await self.db.execute(active)).scalar() or 0
        indexed = (await self.db.execute(active.where(Document.status == "indexed"))).scalar() or 0
        total_size = (await self.db.execute(
            select(func.coalesce(func.sum(Document.file_size), 0)).where(
                Document.is_deleted.is_(False)
            )
        )).scalar() or 0
        rows = (await self.db.execute(
            select(Document.file_type, func.count(Document.id))
            .where(Document.is_deleted.is_(False)).group_by(Document.file_type)
            .order_by(func.count(Document.id).desc())
        )).all()
        return {"total": total, "indexed": indexed, "total_size_bytes": int(total_size),
                "total_size_label": fmt_size(int(total_size)),
                "by_type": [{"type": t, "count": c} for t, c in rows]}

    async def upload(self, file_content: bytes, filename: str, user_id: uuid.UUID,
                     collection_id: uuid.UUID | None = None,
                     chunk_size: int = 512, chunk_overlap: int = 64) -> Document:
        """上传文件：校验格式和大小，写入磁盘，提取文本，落库后调度后台索引。

        Args:
            file_content: 文件二进制内容。
            filename: 原始文件名。
            user_id: 上传用户 UUID。
            collection_id: 归属集合 UUID（None=未分组）。
            chunk_size: 切块大小（字符），默认 512。
            chunk_overlap: 相邻分块重叠（字符），默认 64。

        Returns:
            持久化后的 Document 实例（status=processing，进度后台更新）。

        Raises:
            ValueError: 不支持的文件格式或文件超过 10MB。
        """
        filename = fix_filename(filename)
        ext = Path(filename or "unknown").suffix.lower()
        if ext not in ALLOWED_UPLOAD_EXT:
            raise ValueError(f"不支持格式: {ext}")
        if len(file_content) > MAX_UPLOAD_SIZE:
            raise ValueError("文件不能超过 10MB")
        validate_upload(filename or "upload", file_content)

        safe_name = safe_filename(filename or "upload")
        filepath = UPLOAD_DIR / safe_name
        filepath.write_bytes(file_content)
        content = extract_text(filepath)

        doc = _make_doc(user_id, filename, ext.lstrip("."), content, len(file_content),
                        safe_name,
                        collection_id=collection_id,
                        chunk_size=chunk_size, chunk_overlap=chunk_overlap)
        self.db.add(doc)
        try:
            await self.db.flush()
        except Exception:
            filepath.unlink(missing_ok=True)
            raise

        _schedule_index(doc.id, filename, content, chunk_size, chunk_overlap)
        return doc

    async def import_url(self, url: str, user_id: uuid.UUID) -> Document:
        """从 URL 抓取网页内容作为文档导入，落库后调度后台索引。

        Args:
            url: 目标 URL。
            user_id: 导入用户 UUID。

        Returns:
            持久化后的 Document 实例。

        Raises:
            ValueError: URL 抓取失败时抛出。
        """
        try:
            rd = await load_url(url)
        except ImportError as e:
            raise ValueError(str(e)) from e
        except ValueError:
            raise  # loader 校验类错误（scheme/host/大小）消息已固定，直接透传
        except Exception:
            logger.warning("URL 抓取失败: url=%s", url, exc_info=True)
            raise ValueError("URL 抓取失败，请检查链接") from None

        content = rd.page_content[:100000]
        fn = url.rsplit("/", 1)[-1] or "webpage"
        doc = _make_doc(user_id, fn, "html", content, len(content.encode("utf-8")))
        self.db.add(doc)
        await self.db.flush()
        _schedule_index(doc.id, fn, content, doc.chunk_size, doc.chunk_overlap)
        return doc

    async def index_text_sync(self, user_id: uuid.UUID, text: str, filename: str,
                              collection_id: uuid.UUID | None = None
                              ) -> tuple[Document, int]:
        """同步索引文本并落库（/rag/index 与 /rag/index/file 用），完成后 status=indexed。

        复用 _chunk_writer 逐批落库；全程持全局索引锁，与后台索引任务串行
        （防并发写竞态）。索引失败置 error 后抛出，调用方转 4xx/5xx。

        Args:
            user_id: 当前用户 UUID。
            text: 待索引文本。
            filename: 文件名（RAG source 标识）。
            collection_id: 归属集合 UUID（None=未分组）。

        Returns:
            (持久化的 Document 实例, 分块总数)。
        """
        ext = Path(filename or "text").suffix.lstrip(".").lower() or "txt"
        doc = _make_doc(user_id, filename, ext, text, len(text.encode("utf-8")),
                        collection_id=collection_id)
        self.db.add(doc)
        await self.db.flush()
        try:
            async with INDEX_LOCK:
                await get_rag().index_document_text_with_progress(
                    text, filename=filename,
                    progress_cb=_chunk_writer(self.db, doc, doc.id),
                    doc_id=str(doc.id),
                    db=self.db, user_id=user_id,
                )
        except Exception:
            doc.status = "error"
            doc.error_message = "RAG 索引失败"
            await self.db.flush()
            raise
        doc.status = "indexed"
        doc.error_message = None
        await self.db.flush()
        return doc, doc.chunks_total

    async def soft_delete(self, doc_id: uuid.UUID) -> Document | None:
        """软删除文档，同时清理 RAG 索引。

        Args:
            doc_id: 文档 UUID。

        Returns:
            已软删除的 Document 实例，不存在或已删除返回 None。
        """
        doc = await self._get_active_doc(doc_id)
        if not doc:
            return None
        doc.is_deleted = True
        # 显式删该文档的切片 + 向量（repository 显式清理，不依赖 DB 外键 CASCADE）
        await _delete_chunks(self.db, [doc_id])
        await self.db.flush()
        await _remove_rag(str(doc.id))
        return doc

    async def bulk_delete(self, ids: list[str]) -> int:
        """批量软删除文档。

        Args:
            ids: 文档 UUID 字符串列表。

        Returns:
            实际成功删除的文档数量。
        """
        deleted = 0
        deleted_docs: list[Document] = []
        for id_str in ids:
            try:
                uid = uuid.UUID(id_str)
            except ValueError:
                continue  # 非法 UUID 条目跳过，不计入删除数
            doc = await self._get_active_doc(uid)
            if doc:
                doc.is_deleted = True
                deleted += 1
                deleted_docs.append(doc)
        if deleted_docs:
            # 显式删切片（repository 显式清理，不依赖 DB 外键 CASCADE）+ 清内存 RAG 索引
            await _delete_chunks(self.db, [d.id for d in deleted_docs])
            for d in deleted_docs:
                await _remove_rag(str(d.id))
        await self.db.flush()
        return deleted

    async def reindex(self, doc_id: uuid.UUID) -> Document | None:
        """重建文档的 RAG 索引 —— 置 processing 后调度后台任务，立即返回。

        Args:
            doc_id: 文档 UUID。

        Returns:
            重新索引中的 Document 实例，不存在或已删除返回 None。

        Raises:
            ValueError: 文档无内容可索引时抛出。
        """
        doc = await self._get_active_doc(doc_id)
        if not doc:
            return None
        if not doc.content:
            raise ValueError("文档无内容可索引")
        return await self._reset_and_schedule(doc)

    async def update(self, doc_id: uuid.UUID,
                     chunk_size: int | None = None,
                     chunk_overlap: int | None = None) -> Document | None:
        """更新文档切块参数并按新参数重建索引 —— 落库后调度后台任务，立即返回。

        Args:
            doc_id: 文档 UUID。
            chunk_size: 新切块大小，None 表示不修改。
            chunk_overlap: 新重叠字符数，None 表示不修改。

        Returns:
            更新后的 Document 实例，不存在或已删除返回 None。
        """
        doc = await self._get_active_doc(doc_id)
        if not doc:
            return None
        if chunk_size is not None:
            doc.chunk_size = chunk_size
        if chunk_overlap is not None:
            doc.chunk_overlap = chunk_overlap
        return await self._reset_and_schedule(doc)

    @staticmethod
    def get_filepath(doc: Document) -> Path | None:
        """获取文档的本地文件路径，校验路径安全性。

        Args:
            doc: Document 实例。

        Returns:
            文件的 Path 对象，路径不安全或文件不存在返回 None。
        """
        if doc.file_path:
            fp = (UPLOAD_DIR / doc.file_path).resolve()
            # is_relative_to 严格按路径层级判定，替代易绕过的 startswith 前缀判断
            if fp.is_relative_to(UPLOAD_DIR.resolve()) and fp.exists():
                return fp
        return None

    @staticmethod
    def doc_to_dict(d: Document) -> dict[str, Any]:
        """将 Document ORM 实例转换为 API 响应字典。

        Args:
            d: Document 实例。

        Returns:
            包含 id/filename/file_type/file_size/content/status/error_message/
            chunks_total/chunks_indexed/collection_id/created_at/updated_at 的字典。
        """
        return {"id": str(d.id), "code": d.code or "",
                "filename": d.filename or "", "file_type": d.file_type or "",
                "file_size": d.file_size or 0, "content": d.content or "",
                "status": d.status or "processing", "error_message": d.error_message or "",
                "chunks_total": d.chunks_total or 0, "chunks_indexed": d.chunks_indexed or 0,
                "collection_id": str(d.collection_id) if d.collection_id else "",
                "chunk_size": d.chunk_size or 512,
                "chunk_overlap": d.chunk_overlap if d.chunk_overlap is not None else 64,
                "created_at": d.created_at.isoformat() if d.created_at else "",
                "updated_at": d.updated_at.isoformat() if d.updated_at else ""}
