"""公共知识库解析、切块、向量与权限边界测试。"""

from types import SimpleNamespace

import pytest

from app import knowledge
from app.errors import ApiError


def test_parse_utf8_txt():
    pages = knowledge.parse_document('care.txt', '心血管疾病科普内容。'.encode('utf-8'))
    assert pages == [{'page': 1, 'text': '心血管疾病科普内容。'}]


def test_parse_gb18030_txt():
    content = '日常护理资料'.encode('gb18030')
    pages = knowledge.parse_document('care.txt', content)
    assert pages[0]['text'] == '日常护理资料'


def test_reject_unsupported_document_type():
    with pytest.raises(ApiError):
        knowledge.parse_document('case.pdf.exe', b'not a document')


def test_reject_scanned_or_empty_pdf_text(monkeypatch):
    class EmptyPage:
        def extract_text(self):
            return ''

    class FakeReader:
        is_encrypted = False
        pages = [EmptyPage()]

    monkeypatch.setattr(knowledge, 'PdfReader', lambda *_args, **_kwargs: FakeReader())
    with pytest.raises(ApiError, match='未能从文件中提取文字'):
        knowledge.parse_document('scan.pdf', b'%PDF-mock')


def test_split_text_has_context_overlap():
    source = ('第一段内容。' * 120) + '\n' + ('第二段内容。' * 120)
    chunks = knowledge.split_text(source, chunk_size=200, overlap=30)
    assert len(chunks) > 1
    assert all(chunk for chunk in chunks)
    assert any(chunks[index][-10:] in chunks[index + 1][:40] for index in range(len(chunks) - 1))


def test_mock_embedding_has_configured_dimension_and_is_normalized(monkeypatch):
    monkeypatch.setattr(
        knowledge,
        'get_settings',
        lambda: SimpleNamespace(
            knowledge_embedding_provider='mock',
            knowledge_vector_size=128,
        ),
    )
    vectors = knowledge.embed_texts(['陪诊服务流程', '医院就诊准备'])
    assert len(vectors) == 2
    assert all(len(vector) == 128 for vector in vectors)
    assert all(abs(sum(value * value for value in vector) - 1.0) < 1e-6 for vector in vectors)


def test_openai_compatible_embedding_provider(monkeypatch):
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {'data': [{'index': 0, 'embedding': [0.5, 0.5, 0.5, 0.5]}]}

    def fake_post(url, **kwargs):
        captured['url'] = url
        captured.update(kwargs)
        return FakeResponse()

    monkeypatch.setattr(
        knowledge,
        'get_settings',
        lambda: SimpleNamespace(
            knowledge_embedding_provider='openai_compatible',
            knowledge_embedding_api_url='https://embedding.example.test/v1/embeddings',
            knowledge_embedding_api_token='embedding-secret',
            knowledge_embedding_model='test-embedding',
            knowledge_vector_size=4,
            qdrant_timeout_seconds=5,
        ),
    )
    monkeypatch.setattr(knowledge.httpx, 'post', fake_post)

    vectors = knowledge.embed_texts(['测试文本'])
    assert vectors == [[0.5, 0.5, 0.5, 0.5]]
    assert captured['json'] == {'model': 'test-embedding', 'input': ['测试文本']}
    assert captured['headers']['Authorization'] == 'Bearer embedding-secret'


def test_embedding_rejects_dimension_mismatch(monkeypatch):
    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {'data': [{'index': 0, 'embedding': [0.1, 0.2]}]}

    monkeypatch.setattr(
        knowledge,
        'get_settings',
        lambda: SimpleNamespace(
            knowledge_embedding_provider='openai_compatible',
            knowledge_embedding_api_url='https://embedding.example.test/v1/embeddings',
            knowledge_embedding_api_token='',
            knowledge_embedding_model='test-embedding',
            knowledge_vector_size=4,
            qdrant_timeout_seconds=5,
        ),
    )
    monkeypatch.setattr(knowledge.httpx, 'post', lambda *args, **kwargs: FakeResponse())

    with pytest.raises(ApiError, match='Embedding 模型配置'):
        knowledge.embed_texts(['测试文本'])


def test_qdrant_memory_roundtrip(monkeypatch):
    monkeypatch.setattr(
        knowledge,
        'get_settings',
        lambda: SimpleNamespace(
            qdrant_url=':memory:',
            qdrant_api_key='',
            qdrant_timeout_seconds=5,
            qdrant_collection='test_knowledge',
            knowledge_embedding_provider='mock',
            knowledge_vector_size=64,
        ),
    )
    knowledge.get_qdrant_client.cache_clear()
    try:
        knowledge.upsert_chunks(
            'doc-test',
            '测试知识',
            'test.txt',
            'medical',
            [{'page': 1, 'content': '高血压患者应遵循医生制定的治疗方案。', 'index': 0}],
        )
        results = knowledge.search_chunks('高血压治疗方案', top_k=3, category='medical')
        assert len(results) == 1
        assert results[0]['documentId'] == 'doc-test'
        assert results[0]['title'] == '测试知识'
        assert results[0]['page'] == 1

        knowledge.delete_document_vectors('doc-test')
        assert knowledge.search_chunks('高血压治疗方案', top_k=3) == []
    finally:
        knowledge.get_qdrant_client.cache_clear()


def test_chunks_keep_pdf_page_metadata():
    chunks = knowledge.chunks_from_pages(
        [{'page': 3, 'text': '心内科就诊流程。' * 30}],
        chunk_size=100,
        overlap=10,
    )
    assert chunks
    assert all(item['page'] == 3 for item in chunks)
    assert [item['index'] for item in chunks] == list(range(len(chunks)))


def test_document_split_keeps_page_numbers_for_each_page():
    chunks = knowledge.chunks_from_pages(
        [
            {'page': 1, 'text': '第一页内容。' * 20},
            {'page': 2, 'text': '第二页内容。' * 20},
        ],
        chunk_size=80,
        overlap=10,
    )
    assert {item['page'] for item in chunks} == {1, 2}


def test_knowledge_management_requires_server_admin_token(client, monkeypatch):
    from types import SimpleNamespace

    from app.routers import knowledge as knowledge_router

    monkeypatch.setattr(
        knowledge_router,
        'get_settings',
        lambda: SimpleNamespace(knowledge_admin_token='test-admin-secret'),
    )

    denied = client.get('/api/v1/admin/knowledge/documents')
    assert denied.status_code == 403

    allowed = client.get(
        '/api/v1/admin/knowledge/documents',
        headers={'X-Knowledge-Admin-Token': 'test-admin-secret'},
    )
    assert allowed.status_code == 200
    assert allowed.json()['data'] == []


def test_knowledge_search_requires_login_and_returns_source_metadata(client, monkeypatch):
    from app.routers import knowledge as knowledge_router
    from conftest import DEMO_USER, PREFIX, auth, login

    monkeypatch.setattr(
        knowledge_router.knowledge_service,
        'search_chunks',
        lambda query, top_k, category: [
            {
                'documentId': 'doc-1',
                'title': '高血压健康科普',
                'filename': 'hypertension.pdf',
                'category': 'medical',
                'page': 2,
                'content': '日常管理应遵循医生的个体化建议。',
                'score': 0.91,
            }
        ],
    )

    unauthorized = client.post(
        f'{PREFIX}/knowledge/search',
        json={'query': '高血压日常管理', 'topK': 3},
    )
    assert unauthorized.status_code == 401

    token = login(client, DEMO_USER)
    response = client.post(
        f'{PREFIX}/knowledge/search',
        json={'query': '高血压日常管理', 'topK': 3, 'category': 'medical'},
        headers=auth(token),
    )
    assert response.status_code == 200
    source = response.json()['data']['sources'][0]
    assert source['title'] == '高血压健康科普'
    assert source['page'] == 2
