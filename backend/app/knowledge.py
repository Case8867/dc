"""公共知识库：文档解析、分块、Embedding 与 Qdrant 检索。"""

import logging
import re
import uuid
from functools import lru_cache
from io import BytesIO
from pathlib import Path

import httpx  # 保留模块级引用，兼容既有测试对 knowledge.httpx.post 的替换
from docx import Document as WordDocument
from pypdf import PdfReader
from qdrant_client import QdrantClient, models as qmodels

from .config import get_settings
from .errors import ApiError, bad_request, unavailable
from .knowledge_providers import get_embedding_provider
from .knowledge_providers import mock_embedding as _mock_embedding

logger = logging.getLogger('ancheng.knowledge')

CATEGORIES = {'medical', 'nursing', 'official_guidance', 'platform'}
SUPPORTED_EXTENSIONS = {'.pdf', '.docx', '.txt'}
MAX_EXTRACTED_CHARS = 500_000
MAX_CHUNKS_PER_DOCUMENT = 5_000


@lru_cache
def get_qdrant_client() -> QdrantClient:
    settings = get_settings()
    if settings.qdrant_url == ':memory:':
        return QdrantClient(location=':memory:')
    return QdrantClient(
        url=settings.qdrant_url,
        api_key=settings.qdrant_api_key or None,
        timeout=settings.qdrant_timeout_seconds,
    )


def ensure_collection(client: QdrantClient | None = None) -> QdrantClient:
    settings = get_settings()
    client = client or get_qdrant_client()
    try:
        if not client.collection_exists(settings.qdrant_collection):
            client.create_collection(
                collection_name=settings.qdrant_collection,
                vectors_config=qmodels.VectorParams(
                    size=settings.knowledge_vector_size,
                    distance=qmodels.Distance.COSINE,
                ),
            )
    except Exception as error:
        logger.warning('Qdrant 集合初始化失败: %s', type(error).__name__)
        raise unavailable('知识库向量服务暂不可用，请检查 Qdrant 服务') from error
    return client


def parse_document(filename: str, payload: bytes) -> list[dict]:
    """解析受支持的文档；返回按页组织的纯文本，不执行 OCR。"""
    extension = Path(filename.replace('\\', '/')).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise bad_request('仅支持 PDF、DOCX 或 TXT 文件')

    pages: list[dict] = []
    try:
        if extension == '.pdf':
            reader = PdfReader(BytesIO(payload))
            if reader.is_encrypted:
                raise bad_request('PDF 已加密，请上传未加密版本')
            for index, page in enumerate(reader.pages, start=1):
                pages.append({'page': index, 'text': page.extract_text() or ''})
        elif extension == '.docx':
            document = WordDocument(BytesIO(payload))
            pieces = [item.text for item in document.paragraphs if item.text.strip()]
            for table in document.tables:
                for row in table.rows:
                    cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                    if cells:
                        pieces.append(' | '.join(cells))
            pages.append({'page': 1, 'text': '\n'.join(pieces)})
        else:
            try:
                text = payload.decode('utf-8-sig')
            except UnicodeDecodeError:
                try:
                    text = payload.decode('gb18030')
                except UnicodeDecodeError as error:
                    raise bad_request('TXT 编码无法识别，请另存为 UTF-8 后上传') from error
            pages.append({'page': 1, 'text': text})
    except ApiError:
        raise
    except Exception as error:
        logger.info('文档解析失败: %s', type(error).__name__)
        raise bad_request('文件解析失败，请确认文件没有损坏') from error

    total = sum(len(item['text']) for item in pages)
    if total > MAX_EXTRACTED_CHARS:
        raise ApiError(413, '文档提取文本过长，请拆分后上传')
    if not any(item['text'].strip() for item in pages):
        raise bad_request('未能从文件中提取文字；扫描版 PDF 暂不支持，请先进行文字识别')
    return pages


def split_text(text: str, chunk_size: int = 700, overlap: int = 100) -> list[str]:
    """按字符数切块，优先在段落/句末断开，并保留有限上下文重叠。"""
    normalized = re.sub(r'[ \t]+', ' ', text or '')
    normalized = re.sub(r'\n{3,}', '\n\n', normalized).strip()
    if not normalized:
        return []
    if chunk_size < 1 or overlap < 0 or overlap >= chunk_size:
        raise ValueError('chunk_size/overlap 参数不合法')

    chunks = []
    start = 0
    while start < len(normalized):
        end = min(start + chunk_size, len(normalized))
        if end < len(normalized):
            floor = start + int(chunk_size * 0.55)
            candidates = [
                normalized.rfind('\n', floor, end),
                normalized.rfind('。', floor, end),
                normalized.rfind('！', floor, end),
                normalized.rfind('？', floor, end),
                normalized.rfind(';', floor, end),
                normalized.rfind('；', floor, end),
            ]
            boundary = max(candidates)
            if boundary > floor:
                end = boundary + 1
        chunk = normalized[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(normalized):
            break
        start = max(start + 1, end - overlap)
    return chunks


def chunks_from_pages(pages: list[dict], chunk_size: int, overlap: int) -> list[dict]:
    chunks = []
    for item in pages:
        for content in split_text(item['text'], chunk_size, overlap):
            chunks.append({'page': item['page'], 'content': content, 'index': len(chunks)})
    if not chunks:
        raise bad_request('文档没有可入库的文字内容')
    if len(chunks) > MAX_CHUNKS_PER_DOCUMENT:
        raise ApiError(413, '文档切块数量过多，请拆分后上传')
    return chunks


def embed_texts(texts: list[str]) -> list[list[float]]:
    settings = get_settings()
    if not texts:
        return []
    return get_embedding_provider(settings).embed_texts(texts)


def upsert_chunks(
    document_id: str,
    title: str,
    filename: str,
    category: str,
    chunks: list[dict],
) -> None:
    settings = get_settings()
    vectors = embed_texts([item['content'] for item in chunks])
    client = ensure_collection()
    points = []
    for chunk, vector in zip(chunks, vectors, strict=True):
        points.append(
            qmodels.PointStruct(
                id=str(uuid.uuid4()),
                vector=vector,
                payload={
                    'document_id': document_id,
                    'title': title,
                    'filename': filename,
                    'category': category,
                    'page': chunk['page'],
                    'chunk_index': chunk['index'],
                    'content': chunk['content'],
                },
            )
        )
    try:
        for offset in range(0, len(points), 128):
            client.upsert(
                collection_name=settings.qdrant_collection,
                points=points[offset:offset + 128],
                wait=True,
            )
    except Exception as error:
        logger.warning('知识库向量写入失败: %s', type(error).__name__)
        try:
            delete_document_vectors(document_id)
        except Exception:
            pass
        raise unavailable('知识库向量写入失败，请检查 Qdrant 服务') from error


def delete_document_vectors(document_id: str) -> None:
    settings = get_settings()
    client = ensure_collection()
    try:
        client.delete(
            collection_name=settings.qdrant_collection,
            points_selector=qmodels.FilterSelector(
                filter=qmodels.Filter(
                    must=[
                        qmodels.FieldCondition(
                            key='document_id',
                            match=qmodels.MatchValue(value=document_id),
                        )
                    ]
                )
            ),
            wait=True,
        )
    except Exception as error:
        logger.warning('知识库向量删除失败: %s', type(error).__name__)
        raise unavailable('知识库向量删除失败，请稍后重试') from error


def search_chunks(query: str, top_k: int = 5, category: str | None = None) -> list[dict]:
    settings = get_settings()
    vector = embed_texts([query])[0]
    client = ensure_collection()
    query_filter = None
    if category:
        query_filter = qmodels.Filter(
            must=[
                qmodels.FieldCondition(
                    key='category',
                    match=qmodels.MatchValue(value=category),
                )
            ]
        )
    try:
        response = client.query_points(
            collection_name=settings.qdrant_collection,
            query=vector,
            query_filter=query_filter,
            limit=top_k,
            with_payload=True,
        )
    except Exception as error:
        logger.warning('知识库检索失败: %s', type(error).__name__)
        raise unavailable('知识库检索暂不可用，请稍后重试') from error

    results = []
    for point in response.points:
        payload = point.payload or {}
        results.append(
            {
                'documentId': payload.get('document_id', ''),
                'title': payload.get('title', ''),
                'filename': payload.get('filename', ''),
                'category': payload.get('category', ''),
                'page': payload.get('page', 1),
                'content': payload.get('content', ''),
                'score': float(point.score or 0),
            }
        )
    return results
