"""RAG API。

POST   /api/v1/rag/index          → 索引文本（落库）→ 分块 → 向量化
POST   /api/v1/rag/index/file     → 索引文本文件（校验）→ 落库 → 分块 → 向量化
POST   /api/v1/rag/search         → 混合检索（document:read；外部主体仅见授权集合）
POST   /api/v1/rag/query          → 增强生成（document:read；可选 collection_id，同 search 边界）
GET    /api/v1/rag/stats          → 索引统计（document:read）
DELETE /api/v1/rag/clear          → 清空索引（内存 + chunks，未删文档复位 processing）

检索边界：站内 JWT 全量共享；外部主体（API Key / Agent SA）仅可见
collection_access 授权集合；显式带未授权 collection_id → 403。
"""

import logging
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_retrieval_subject, require_permission
from src.core.upload_config import ALLOWED_UPLOAD_EXT, MAX_UPLOAD_SIZE, validate_upload
from src.crud.document_repository import DocumentRepository
from src.infra.database import get_db
from src.models.collection import Collection
from src.models.document import Document
from src.models.document_chunk import DocumentChunk
from src.models.user import User
from src.rag.pipeline import get_rag
from src.schemas.rag import IndexTextRequest, QueryRequest, SearchRequest
from src.services.retrieval_boundary import (
    CollectionNotAuthorizedError,
    RetrievalSubject,
    resolve_sources,
)

router = APIRouter(prefix="/rag", tags=["rag"])
logger = logging.getLogger(__name__)


async def _scope_sources(
    db: AsyncSession,
    subject: RetrievalSubject,
    collection_id: Any,
) -> set[str] | None:
    """把检索主体的可见范围解析为 sources。

    站内（internal）保持现状：带集合 → 该集合文件名（不存在 404），不带 → 全量；
    外部主体 → resolve_sources 授权白名单，显式越权/不存在的集合一律 403
    （不暴露集合存在性 oracle）。
    """
    if subject.is_external:
        try:
            return await resolve_sources(db, subject, collection_id)
        except CollectionNotAuthorizedError:
            raise HTTPException(status_code=403, detail="无权检索该集合") from None
    if collection_id is not None:
        collection = await db.get(Collection, collection_id)
        if not collection:
            raise HTTPException(status_code=404, detail="集合不存在")
        return set(await DocumentRepository(db).list_sources_by_collection(collection_id))
    return None


@router.post("/index")
async def index_text(
    req: IndexTextRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("document", "write")),
) -> dict[str, Any]:
    """索引文本 —— 落库 Document + 同步索引进 chunks，完成后 status=indexed。"""
    try:
        _doc, count = await DocumentRepository(db).index_text_sync(
            user.id, req.text, req.filename)
    except Exception:
        logger.exception("RAG 文本索引失败: filename=%s", req.filename)
        raise HTTPException(status_code=500, detail="索引失败，请稍后再试") from None
    return {
        "chunks": count,
        "filename": req.filename,
        "total_chunks": get_rag().stats()["chunks"],
    }


@router.post("/index/file")
async def index_file(
    file: UploadFile,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("document", "write")),
) -> dict[str, Any]:
    """上传文本文件并索引 —— 流式读 + 白名单 + 魔数校验后同步落库。"""
    filename = file.filename or ""
    if not filename:
        raise HTTPException(status_code=400, detail="缺少文件名")
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_UPLOAD_EXT:
        raise HTTPException(status_code=400, detail=f"不支持格式: {ext}")
    size = 0
    chunks: list[bytes] = []
    while chunk := await file.read(1024 * 1024):
        size += len(chunk)
        if size > MAX_UPLOAD_SIZE:
            raise HTTPException(status_code=413, detail="文件不能超过 10MB")
        chunks.append(chunk)
    content = b"".join(chunks)
    if not content:
        raise HTTPException(status_code=400, detail="文件内容为空")
    try:
        validate_upload(filename, content)
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400,
                            detail="仅支持 UTF-8 编码的文本文件") from None
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    try:
        _doc, count = await DocumentRepository(db).index_text_sync(
            user.id, text, filename)
    except Exception:
        logger.exception("RAG 文件索引失败: filename=%s", filename)
        raise HTTPException(status_code=500, detail="索引失败，请稍后再试") from None
    return {
        "chunks": count,
        "filename": filename,
        "file_size": size,
        "total_chunks": get_rag().stats()["chunks"],
    }


@router.post("/search")
async def search(
    req: SearchRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("document", "read")),
    subject: RetrievalSubject = Depends(get_retrieval_subject),
) -> dict[str, Any]:
    """混合检索 —— 返回最相关的文档块，可指定集合限定检索范围。

    站内 JWT 全量（现状）；外部主体仅检索被授权集合，显式越权集合 403。
    """
    sources = await _scope_sources(db, subject, req.collection_id)
    results = await get_rag().search(req.query, req.top_k, sources=sources)
    return {"query": req.query, "results": results, "total": len(results)}


@router.post("/query")
async def query(
    req: QueryRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("document", "read")),
    subject: RetrievalSubject = Depends(get_retrieval_subject),
) -> dict[str, Any]:
    """增强生成 —— 检索 + LLM 整合回答（带来源标注，边界同 /search）。"""
    sources = await _scope_sources(db, subject, req.collection_id)
    try:
        answer, srcs = await get_rag().query(req.question, req.top_k, sources=sources)
        return {"question": req.question, "answer": answer, "sources": srcs}
    except Exception:
        raise HTTPException(status_code=500, detail="增强生成失败") from None


@router.get("/stats")
async def rag_stats(user: User = Depends(require_permission("document", "read"))) -> dict[str, Any]:
    """[GET /api/v1/rag/stats] 获取 RAG 索引统计信息。"""
    return get_rag().stats()


@router.delete("/clear", status_code=204)
async def rag_clear(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("document", "write")),
) -> None:
    """[DELETE /api/v1/rag/clear] 清空全部 RAG 索引（内存 + chunks 表 + 查询缓存）。

    未删除文档状态复位为 processing（清错误），前端可重新索引。
    """
    await db.execute(delete(DocumentChunk).execution_options(synchronize_session=False))
    await db.execute(
        update(Document)
        .where(Document.is_deleted.is_(False))
        .values(status="processing", error_message=None,
                chunks_total=0, chunks_indexed=0)
        .execution_options(synchronize_session=False)
    )
    await get_rag().clear()
