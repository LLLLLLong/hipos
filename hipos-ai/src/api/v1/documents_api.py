"""知识库 API —— 文件存本地 uploads/，元数据 + 提取文本存 DB。

GET    /api/v1/documents               → 文档列表（搜索/分页/筛选/排序）
GET    /api/v1/documents/stats         → 统计概览
POST   /api/v1/documents               → 上传文件(落库后后台RAG索引, 立即返回
processing, 可带切块参数)
POST   /api/v1/documents/preview-chunks → 分块预览（纯计算不落库, 临时文件提取文本后切块）
POST   /api/v1/documents/url           → URL 导入
POST   /api/v1/documents/bulk-delete   → 批量删除
GET    /api/v1/documents/{id}          → 文档详情
GET    /api/v1/documents/{id}/chunks   → 文档分块查询（从 document_chunks 表读取）
GET    /api/v1/documents/{id}/download → 下载原始文件
POST   /api/v1/documents/{id}/reindex  → 重新索引
PUT    /api/v1/documents/{id}          → 更新切块参数并重新索引
DELETE /api/v1/documents/{id}          → 软删除
"""

import logging
import tempfile
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import require_internal_permission, require_permission
from src.core.pagination import paginate
from src.core.upload_config import ALLOWED_UPLOAD_EXT, MAX_UPLOAD_SIZE, validate_upload
from src.crud.document_repository import (
    DocumentRepository,
    _resolve_user,
)
from src.infra.database import get_db
from src.models.collection import Collection
from src.models.document_chunk import DocumentChunk
from src.models.user import User
from src.rag.file_utils import extract_text
from src.rag.splitter import RecursiveCharacterSplitter
from src.schemas.document import (
    BulkDeleteRequest,
    DocumentUpdate,
    UrlUploadRequest,
)

router = APIRouter(prefix="/documents", tags=["documents"])
logger = logging.getLogger(__name__)


def _validate_chunk_params(chunk_size: int, chunk_overlap: int) -> None:
    """切块参数合法性校验 —— 重叠必须小于块大小，否则切块死循环。"""
    if chunk_overlap >= chunk_size:
        raise HTTPException(status_code=400, detail="chunk_overlap 必须小于 chunk_size")


# ── 查询 ───────────────────────────────────────────────

@router.get("")
async def list_documents(
    keyword: str = Query(""), file_type: str | None = None,
    collection_id: uuid.UUID | None = None,
    sort_by: str = Query("created_at", alias="sortBy"),
    sort_order: str = Query("desc", alias="sortOrder"),
    page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_internal_permission("document", "read")),
) -> dict[str, Any]:
    """[GET /api/v1/documents] 文档列表（支持搜索/类型/集合筛选/排序/分页）。

    读面仅站内 JWT（documents CRUD 归站内管理；外部主体唯一合法出口 = RAG 检索面）。
    """
    repo = DocumentRepository(db)
    docs, total = await repo.list_all(
        keyword=keyword, file_type=file_type, collection_id=collection_id,
        sort_by=sort_by, sort_order=sort_order, page=page, page_size=page_size,
    )
    return paginate([repo.doc_to_dict(d) for d in docs], total, page, page_size)


@router.get("/stats")
async def document_stats(
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_internal_permission("document", "read")),
) -> dict[str, Any]:
    """[GET /api/v1/documents/stats] 文档统计概览 —— 总数/大小/类型分布（仅站内）。"""
    return await DocumentRepository(db).get_stats()


@router.get("/{doc_id}")
async def get_document(doc_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                        _user: User = Depends(require_internal_permission("document", "read"))
                        ) -> dict[str, Any]:
    """[GET /api/v1/documents/{id}] 文档详情（含提取文本，仅站内）。已删除文档返回 404。"""
    repo = DocumentRepository(db)
    doc = await repo.get_by_id(doc_id)
    if not doc or doc.is_deleted:
        raise HTTPException(status_code=404, detail="文档不存在")
    return repo.doc_to_dict(doc)


@router.get("/{doc_id}/chunks")
async def document_chunks(doc_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                           _user: User = Depends(require_internal_permission("document", "read"))
                           ) -> dict[str, Any]:
    """[GET /api/v1/documents/{id}/chunks] 分块查询 —— document_chunks 表切片（仅站内）。"""
    doc = await DocumentRepository(db).get_by_id(doc_id)
    if not doc or doc.is_deleted:
        raise HTTPException(status_code=404, detail="文档不存在")
    rows = (await db.execute(
        select(DocumentChunk)
        .where(DocumentChunk.doc_id == doc_id)
        .order_by(DocumentChunk.chunk_index)
    )).scalars().all()
    return {"total": len(rows),
            "chunk_size": doc.chunk_size or 512,
            "chunk_overlap": doc.chunk_overlap if doc.chunk_overlap is not None else 64,
            "chunks": [
                {"index": r.chunk_index, "text": r.content[:200], "char_count": len(r.content)}
                for r in rows
            ]}


@router.get("/{doc_id}/download", response_model=None)
async def download_document(doc_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                             _user: User = Depends(require_internal_permission("document", "read"))
                             ) -> FileResponse | PlainTextResponse:
    """[GET /api/v1/documents/{id}/download] 下载原始文件（仅站内），若无文件则返回提取文本。"""
    repo = DocumentRepository(db)
    doc = await repo.get_by_id(doc_id)
    if not doc or doc.is_deleted:
        raise HTTPException(status_code=404, detail="文档不存在")
    fp = repo.get_filepath(doc)
    if fp:
        return FileResponse(
            path=str(fp), filename=doc.filename, media_type="application/octet-stream"
        )
    if doc.content:
        download_name = quote(doc.filename + ".txt", safe="")
        return PlainTextResponse(
            content=doc.content,
            media_type="text/plain; charset=utf-8",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{download_name}"},
        )
    raise HTTPException(status_code=404, detail="文件内容不可用")


# ── 写入 ───────────────────────────────────────────────

@router.post("", status_code=201)
async def upload_document(file: UploadFile, db: AsyncSession = Depends(get_db),
                           user: User = Depends(require_permission("document", "write")),
                           collection_id: uuid.UUID | None = Form(None),
                           chunk_size: int = Form(512, ge=64, le=8192),
                           chunk_overlap: int = Form(64, ge=0, le=4096)) -> dict[str, Any]:
    """[POST /api/v1/documents] 上传文件（自动解析文本 + RAG 索引），可指定集合与切块参数。"""
    _validate_chunk_params(chunk_size, chunk_overlap)
    uid = await _resolve_user(db, user)
    if not file.filename:
        raise HTTPException(status_code=400, detail="缺少文件名")
    if collection_id and not await db.get(Collection, collection_id):
        raise HTTPException(status_code=400, detail="集合不存在")
    # 流式块读，避免恶意大文件整体载入内存；超限即中断（413）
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
        repo = DocumentRepository(db)
        return repo.doc_to_dict(await repo.upload(
            content, file.filename, uid, collection_id, chunk_size, chunk_overlap))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception:
        logger.exception("文档上传失败: user_id=%s", uid)
        raise HTTPException(status_code=500, detail="上传失败，请稍后再试") from None


@router.post("/url", status_code=201)
async def import_url(
    data: UrlUploadRequest, db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("document", "write")),
) -> dict[str, Any]:
    """[POST /api/v1/documents/url] 从 URL 抓取网页内容并索引入库。"""
    uid = await _resolve_user(db, user)
    try:
        repo = DocumentRepository(db)
        return repo.doc_to_dict(await repo.import_url(data.url, uid))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/preview-chunks")
async def preview_chunks(file: UploadFile,
                         user: User = Depends(require_permission("document", "write")),
                         chunk_size: int = Form(512, ge=64, le=8192),
                         chunk_overlap: int = Form(64, ge=0, le=4096)) -> dict[str, Any]:
    """[POST /api/v1/documents/preview-chunks] 分块预览 —— 临时文件提取文本后
    按参数切块，纯计算不落库不索引。

    返回每块前 500 字符供向导预览（与列表页内容截断一致，避免大文档全量传输）。
    """
    _validate_chunk_params(chunk_size, chunk_overlap)
    if not file.filename:
        raise HTTPException(status_code=400, detail="缺少文件名")
    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_UPLOAD_EXT:
        raise HTTPException(status_code=400, detail=f"不支持格式: {ext}")
    # 流式块读 + 魔数校验，与上传端点同规则
    size = 0
    blobs: list[bytes] = []
    while chunk := await file.read(1024 * 1024):
        size += len(chunk)
        if size > MAX_UPLOAD_SIZE:
            raise HTTPException(status_code=413, detail="文件不能超过 10MB")
        blobs.append(chunk)
    content = b"".join(blobs)
    if not content:
        raise HTTPException(status_code=400, detail="文件内容为空")
    try:
        validate_upload(file.filename, content)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    # 临时文件后缀用校验过的白名单 ext（临时文件路径由 tempfile 生成，无路径遍历风险）
    with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)
    try:
        text = extract_text(tmp_path)
    finally:
        tmp_path.unlink(missing_ok=True)
    splitter = RecursiveCharacterSplitter(chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    chunks = splitter.split(text or "")
    return {"total": len(chunks), "chunk_size": chunk_size,
            "chunk_overlap": chunk_overlap,
            "chunks": [
                {"index": i, "text": c[:500], "char_count": len(c)}
                for i, c in enumerate(chunks)
            ]}


# ── 删除 + 重索引 ──────────────────────────────────────

@router.post("/bulk-delete")
async def bulk_delete(
    data: BulkDeleteRequest, db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_permission("document", "write")),
) -> dict[str, Any]:
    """[POST /api/v1/documents/bulk-delete] 批量软删除文档。返回实际删除数。"""
    return {"deleted": await DocumentRepository(db).bulk_delete(data.ids),
            "total_requested": len(data.ids)}


@router.post("/{doc_id}/reindex")
async def reindex_document(
    doc_id: uuid.UUID, db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_permission("document", "write")),
) -> dict[str, Any]:
    """[POST /api/v1/documents/{id}/reindex] 重新解析文档并后台重建 RAG 索引，
    立即返回 processing。"""
    repo = DocumentRepository(db)
    try:
        doc = await repo.reindex(doc_id)
        if not doc:
            raise HTTPException(status_code=404, detail="文档不存在")
        return repo.doc_to_dict(doc)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception:
        logger.exception("文档索引失败: doc_id=%s", doc_id)
        raise HTTPException(status_code=500, detail="索引失败") from None


@router.put("/{doc_id}")
async def update_document(
    doc_id: uuid.UUID, data: DocumentUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_permission("document", "write")),
) -> dict[str, Any]:
    """[PUT /api/v1/documents/{id}] 更新文档切块参数并重新索引（调优闭环入口）。"""
    if data.chunk_size is not None and data.chunk_overlap is not None:
        _validate_chunk_params(data.chunk_size, data.chunk_overlap)
    repo = DocumentRepository(db)
    doc = await repo.update(doc_id, data.chunk_size, data.chunk_overlap)
    if not doc:
        raise HTTPException(status_code=404, detail="文档不存在")
    return repo.doc_to_dict(doc)


@router.delete("/{doc_id}", status_code=204)
async def delete_document(doc_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                           _user: User = Depends(require_permission("document", "write"))) -> None:
    """[DELETE /api/v1/documents/{id}] 软删除文档（标记 is_deleted，不删除文件）。"""
    if not await DocumentRepository(db).soft_delete(doc_id):
        raise HTTPException(status_code=404, detail="文档不存在")
