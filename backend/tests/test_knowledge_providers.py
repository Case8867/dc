"""知识库 Embedding Provider 测试：覆盖 mock、Ollama 与 OpenAI 兼容实现。"""

from types import SimpleNamespace

import httpx
import pytest
from pydantic import ValidationError

from app import knowledge, knowledge_providers
from app.config import Settings
from app.errors import ApiError


def _settings(provider='ollama', **overrides):
    values = {
        'knowledge_embedding_provider': provider,
        'knowledge_vector_size': 4,
        'ollama_base_url': 'http://127.0.0.1:11434',
        'ollama_embedding_model': 'bge-m3',
        'ollama_timeout_seconds': 30,
        'knowledge_embedding_api_url': 'https://embedding.example.test/v1/embeddings',
        'knowledge_embedding_api_token': '',
        'knowledge_embedding_model': 'text-embedding-v4',
        'qdrant_timeout_seconds': 5,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class FakeResponse:
    def __init__(self, payload=None, error=None):
        self.payload = payload
        self.error = error

    def raise_for_status(self):
        if self.error is not None:
            raise self.error

    def json(self):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


def test_factory_selects_provider_by_configuration():
    assert isinstance(
        knowledge_providers.get_embedding_provider(_settings('mock')),
        knowledge_providers.MockEmbeddingProvider,
    )
    assert isinstance(
        knowledge_providers.get_embedding_provider(_settings('ollama')),
        knowledge_providers.OllamaEmbeddingProvider,
    )
    assert isinstance(
        knowledge_providers.get_embedding_provider(_settings('openai_compatible')),
        knowledge_providers.OpenAICompatibleEmbeddingProvider,
    )


def test_factory_rejects_unknown_provider():
    with pytest.raises(ApiError) as error:
        knowledge_providers.get_embedding_provider(_settings('unknown'))
    assert error.value.status_code == 503
    assert 'Embedding 模式配置不正确' in error.value.message


def test_mock_provider_keeps_deterministic_normalized_vectors():
    settings = _settings('mock', knowledge_vector_size=32)
    first = knowledge_providers.embed_texts(['陪诊服务流程', '医院就诊准备'], settings)
    second = knowledge_providers.embed_texts(['陪诊服务流程', '医院就诊准备'], settings)

    assert first == second
    assert len(first) == 2
    assert all(len(vector) == 32 for vector in first)
    assert all(abs(sum(value * value for value in vector) - 1.0) < 1e-6 for vector in first)
    assert knowledge_providers.embed_texts([], settings) == []


def test_ollama_provider_posts_batch_to_embed_endpoint(monkeypatch):
    captured = {}

    def fake_post(url, **kwargs):
        captured['url'] = url
        captured.update(kwargs)
        return FakeResponse({'embeddings': [[0.5, 0.5, 0.5, 0.5], [0.25, 0.25, 0.25, 0.25]]})

    monkeypatch.setattr(knowledge_providers.httpx, 'post', fake_post)
    vectors = knowledge_providers.get_embedding_provider(_settings('ollama')).embed_texts(
        ['文本一', '文本二']
    )

    assert vectors == [[0.5, 0.5, 0.5, 0.5], [0.25, 0.25, 0.25, 0.25]]
    assert captured['url'] == 'http://127.0.0.1:11434/api/embed'
    assert captured['json'] == {'model': 'bge-m3', 'input': ['文本一', '文本二']}
    assert captured['headers'] == {'Content-Type': 'application/json'}
    assert captured['timeout'] == 30


def test_ollama_provider_normalizes_base_url_variants():
    provider = knowledge_providers.OllamaEmbeddingProvider(
        _settings('ollama', ollama_base_url='http://127.0.0.1:11434/')
    )
    assert provider.endpoint == 'http://127.0.0.1:11434/api/embed'

    provider = knowledge_providers.OllamaEmbeddingProvider(
        _settings('ollama', ollama_base_url='http://127.0.0.1:11434/api')
    )
    assert provider.endpoint == 'http://127.0.0.1:11434/api/embed'

    provider = knowledge_providers.OllamaEmbeddingProvider(
        _settings('ollama', ollama_base_url='http://127.0.0.1:11434/api/embed')
    )
    assert provider.endpoint == 'http://127.0.0.1:11434/api/embed'


def test_ollama_provider_splits_batches(monkeypatch):
    captured = []

    def fake_post(url, **kwargs):
        captured.append(kwargs['json']['input'])
        size = len(kwargs['json']['input'])
        return FakeResponse({'embeddings': [[0.5, 0.5, 0.5, 0.5] for _ in range(size)]})

    monkeypatch.setattr(knowledge_providers.httpx, 'post', fake_post)
    provider = knowledge_providers.OllamaEmbeddingProvider(_settings('ollama'))
    provider.batch_size = 2

    vectors = provider.embed_texts(['a', 'b', 'c'])

    assert len(vectors) == 3
    assert captured == [['a', 'b'], ['c']]


def test_ollama_provider_requires_base_url_and_model():
    with pytest.raises(ApiError) as error:
        knowledge_providers.get_embedding_provider(
            _settings('ollama', ollama_embedding_model='')
        ).embed_texts(['文本'])
    assert error.value.status_code == 503
    assert 'OLLAMA_EMBEDDING_MODEL' in error.value.message

    with pytest.raises(ApiError) as error:
        knowledge_providers.get_embedding_provider(
            _settings('ollama', ollama_base_url='')
        ).embed_texts(['文本'])
    assert error.value.status_code == 503


def test_ollama_provider_rejects_dimension_and_count_mismatch(monkeypatch):
    monkeypatch.setattr(
        knowledge_providers.httpx,
        'post',
        lambda *args, **kwargs: FakeResponse({'embeddings': [[0.1, 0.2]]}),
    )
    with pytest.raises(ApiError) as error:
        knowledge_providers.get_embedding_provider(_settings('ollama')).embed_texts(['文本'])
    assert error.value.status_code == 502
    assert 'Embedding 模型配置' in error.value.message

    monkeypatch.setattr(
        knowledge_providers.httpx,
        'post',
        lambda *args, **kwargs: FakeResponse({'embeddings': []}),
    )
    with pytest.raises(ApiError) as error:
        knowledge_providers.get_embedding_provider(_settings('ollama')).embed_texts(['文本'])
    assert error.value.status_code == 502


def test_ollama_provider_wraps_http_errors(monkeypatch):
    monkeypatch.setattr(
        knowledge_providers.httpx,
        'post',
        lambda *args, **kwargs: FakeResponse(error=httpx.ConnectError('ollama offline')),
    )
    with pytest.raises(ApiError) as error:
        knowledge_providers.get_embedding_provider(_settings('ollama')).embed_texts(['文本'])
    assert error.value.status_code == 502


def test_knowledge_embed_texts_dispatches_to_ollama(monkeypatch):
    monkeypatch.setattr(knowledge, 'get_settings', lambda: _settings('ollama'))
    monkeypatch.setattr(
        knowledge_providers.httpx,
        'post',
        lambda *args, **kwargs: FakeResponse(
            {'embeddings': [[0.1, 0.1, 0.1, 0.1]]}
        ),
    )

    vectors = knowledge.embed_texts(['知识库文本'])

    assert vectors == [[0.1, 0.1, 0.1, 0.1]]


def test_settings_validate_embedding_provider_name():
    settings = Settings(_env_file=None, knowledge_embedding_provider=' OLLAMA ')
    assert settings.knowledge_embedding_provider == 'ollama'
    assert settings.ollama_base_url == 'http://127.0.0.1:11434'
    assert settings.ollama_timeout_seconds == 60.0

    with pytest.raises(ValidationError):
        Settings(_env_file=None, knowledge_embedding_provider='unknown')

@pytest.mark.parametrize(
    'invalid_value',
    [
        float('nan'),
        float('inf'),
        float('-inf'),
        True,
        False,
        '0.1',
    ],
)
def test_checked_vector_rejects_non_finite_boolean_and_non_numeric_values(invalid_value):
    with pytest.raises(ValueError):
        knowledge_providers._checked_vector([invalid_value, 0.2, 0.3, 0.4], 4)


def test_checked_vector_accepts_finite_integer_and_float_values():
    assert knowledge_providers._checked_vector([1, 0.2, -3, 4.5], 4) == [
        1.0,
        0.2,
        -3.0,
        4.5,
    ]


def test_checked_vector_rejects_integer_outside_float_range():
    with pytest.raises(ValueError):
        knowledge_providers._checked_vector([10**1000, 0.2, 0.3, 0.4], 4)

