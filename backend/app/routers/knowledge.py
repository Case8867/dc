"""公共知识库管理与检索 API。患者个人病历不得上传到此处。"""

import hashlib
import hmac
import logging
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, Header, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from .. import knowledge as knowledge_service
from .. import ratelimit, security
from ..config import get_settings
from ..db import get_db
from ..deps import current_user
from ..errors import ApiError, bad_request, conflict, forbidden, not_found, unavailable
from ..models import KnowledgeDocument, User
from ..views import ok

router = APIRouter(tags=['knowledge'])
logger = logging.getLogger('ancheng.knowledge.api')


class KnowledgeSearchIn(BaseModel):
    query: str = Field(min_length=2, max_length=300)
    topK: int = Field(default=5, ge=1, le=10)
    category: str | None = None


def require_knowledge_admin(
    x_knowledge_admin_token: str | None = Header(default=None),
) -> None:
    expected = get_settings().knowledge_admin_token.strip()
    if not expected:
        raise unavailable('知识库管理尚未配置 KNOWLEDGE_ADMIN_TOKEN')
    if not x_knowledge_admin_token or not hmac.compare_digest(x_knowledge_admin_token, expected):
        raise forbidden('无权管理知识库')


def document_view(document: KnowledgeDocument) -> dict:
    return {
        'id': document.id,
        'title': document.title,
        'filename': document.original_filename,
        'category': document.category,
        'size': document.size,
        'chunkCount': document.chunk_count,
        'createdAt': document.created_at.isoformat() if document.created_at else '',
    }


@router.get('/admin/knowledge/documents', dependencies=[Depends(require_knowledge_admin)])
def list_knowledge_documents(
    limit: int = 50,
    offset: int = 0,
    db: DbSession = Depends(get_db),
):
    if not 1 <= limit <= 100 or offset < 0:
        raise bad_request('分页参数不正确')
    rows = list(
        db.scalars(
            select(KnowledgeDocument)
            .order_by(KnowledgeDocument.created_at.desc())
            .offset(offset)
            .limit(limit)
        ).all()
    )
    return ok([document_view(item) for item in rows])


@router.post('/admin/knowledge/documents', dependencies=[Depends(require_knowledge_admin)])
async def upload_knowledge_document(
    file: UploadFile = File(...),
    title: str = Form(...),
    category: str = Form(...),
    db: DbSession = Depends(get_db),
):
    settings = get_settings()
    clean_title = (title or '').strip()
    clean_category = (category or '').strip()
    filename = Path((file.filename or '').replace('\\', '/')).name
    extension = Path(filename).suffix.lower()
    if not clean_title or len(clean_title) > 120:
        raise bad_request('标题长度应为 1–120 个字符')
    if clean_category not in knowledge_service.CATEGORIES:
        raise bad_request('知识分类无效')
    if not filename or extension not in knowledge_service.SUPPORTED_EXTENSIONS:
        raise bad_request('仅支持 PDF、DOCX 或 TXT 文件')

    payload = await file.read(settings.knowledge_max_file_bytes + 1)
    if not payload:
        raise bad_request('上传文件为空')
    if len(payload) > settings.knowledge_max_file_bytes:
        raise ApiError(413, '知识文档不能超过配置的文件大小限制')

    digest = hashlib.sha256(payload).hexdigest()
    duplicate = db.scalar(
        select(KnowledgeDocument).where(KnowledgeDocument.file_sha256 == digest)
    )
    if duplicate is not None:
        raise conflict('该文件已经入库，请勿重复上传')

    pages = knowledge_service.parse_document(filename, payload)
    chunks = knowledge_service.chunks_from_pages(
        pages,
        settings.knowledge_chunk_size,
        settings.knowledge_chunk_overlap,
    )
    document_id = security.new_id('kdoc-')
    storage_name = document_id + extension
    storage_path = Path(settings.knowledge_storage_dir) / storage_name
    storage_path.parent.mkdir(parents=True, exist_ok=True)
    storage_path.write_bytes(payload)

    try:
        knowledge_service.upsert_chunks(
            document_id,
            clean_title,
            filename,
            clean_category,
            chunks,
        )
        document = KnowledgeDocument(
            id=document_id,
            title=clean_title,
            original_filename=filename[:255],
            category=clean_category,
            storage_name=storage_name,
            file_sha256=digest,
            size=len(payload),
            chunk_count=len(chunks),
            uploaded_by='knowledge-admin',
        )
        db.add(document)
        db.commit()
        db.refresh(document)
        return ok(document_view(document))
    except Exception as error:
        db.rollback()
        try:
            knowledge_service.delete_document_vectors(document_id)
        except Exception:
            logger.warning('文档回滚时未能清除孤立向量')
        storage_path.unlink(missing_ok=True)
        if isinstance(error, ApiError):
            raise
        logger.exception('知识文档入库失败: %s', type(error).__name__)
        raise unavailable('知识文档入库失败，请稍后重试') from error


@router.delete('/admin/knowledge/documents/{document_id}', dependencies=[Depends(require_knowledge_admin)])
def delete_knowledge_document(
    document_id: str,
    db: DbSession = Depends(get_db),
):
    document = db.get(KnowledgeDocument, document_id)
    if document is None:
        raise not_found('知识文档不存在')
    knowledge_service.delete_document_vectors(document.id)
    storage_path = Path(get_settings().knowledge_storage_dir) / document.storage_name
    storage_path.unlink(missing_ok=True)
    db.delete(document)
    db.commit()
    return ok({'deleted': True, 'id': document_id})


@router.post('/knowledge/search')
def search_knowledge(
    payload: KnowledgeSearchIn,
    user: User = Depends(current_user),
):
    query = payload.query.strip()
    if not query:
        raise bad_request('请输入要检索的内容')
    category = (payload.category or '').strip() or None
    if category is not None and category not in knowledge_service.CATEGORIES:
        raise bad_request('知识分类无效')
    ratelimit.check(ratelimit.scoped('knowledge-search', user.id), 30, 60)
    results = knowledge_service.search_chunks(query, payload.topK, category)
    return ok({'query': query, 'sources': results})
