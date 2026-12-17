"""知识库 Embedding Provider：统一接口，支持 mock、本地 Ollama 与 OpenAI 兼容服务。"""

import hashlib
import logging
import math
import re
from abc import ABC, abstractmethod

import httpx

from .config import get_settings
from .errors import ApiError, unavailable

logger = logging.getLogger('ancheng.knowledge')

EMBEDDING_PROVIDER_NAMES = ('mock', 'ollama', 'openai_compatible')
DEFAULT_OLLAMA_BASE_URL = 'http://127.0.0.1:11434'
DEFAULT_OLLAMA_TIMEOUT_SECONDS = 60.0
OLLAMA_BATCH_SIZE = 32
OPENAI_COMPATIBLE_BATCH_SIZE = 64
EMBEDDING_ERROR_MESSAGE = '知识库向量生成失败，请检查 Embedding 模型配置'


class EmbeddingProvider(ABC):
    """Embedding Provider 统一接口。"""

    @abstractmethod
    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """将一组文本转换为等数量的向量列表。"""
        raise NotImplementedError


def mock_embedding(text: str, dimensions: int) -> list[float]:
    """确定性特征哈希，仅用于本地联调；不是可用于正式语义检索的模型。"""
    normalized = re.sub(r'\s+', ' ', text.lower()).strip()
    features = [
        normalized[index:index + size]
        for size in (2, 3)
        for index in range(max(0, len(normalized) - size + 1))
    ]
    features.extend(re.findall(r'[a-z0-9_]+', normalized))
    vector = [0.0] * dimensions
    for feature in features or [normalized]:
        digest = hashlib.blake2b(feature.encode('utf-8'), digest_size=8).digest()
        value = int.from_bytes(digest, 'big')
        position = value % dimensions
        vector[position] += 1.0 if (value >> 8) & 1 else -1.0
    norm = math.sqrt(sum(item * item for item in vector)) or 1.0
    return [item / norm for item in vector]


def _checked_vector(vector, dimensions: int) -> list[float]:
    if not isinstance(vector, list) or len(vector) != dimensions:
        raise ValueError('embedding vector dimension mismatch')

    checked: list[float] = []
    for value in vector:
        # bool 是 int 的子类，但不属于合法的数值向量分量。
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError('embedding vector contains a non-numeric value')
        try:
            numeric_value = float(value)
        except (OverflowError, ValueError) as error:
            raise ValueError('embedding vector contains an invalid number') from error
        if not math.isfinite(numeric_value):
            raise ValueError('embedding vector contains a non-finite number')
        checked.append(numeric_value)
    return checked


class MockEmbeddingProvider(EmbeddingProvider):
    """本地 Mock 向量，保持原有特征哈希算法与输出不变。"""

    def __init__(self, settings) -> None:
        self.dimensions = int(getattr(settings, 'knowledge_vector_size', 1024))

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [mock_embedding(text, self.dimensions) for text in texts]


class OllamaEmbeddingProvider(EmbeddingProvider):
    """本地 Ollama Embedding 服务：POST {base_url}/api/embed。"""

    def __init__(self, settings) -> None:
        if hasattr(settings, 'ollama_base_url'):
            configured_url = settings.ollama_base_url
        elif hasattr(settings, 'knowledge_ollama_base_url'):
            configured_url = settings.knowledge_ollama_base_url
        else:
            configured_url = DEFAULT_OLLAMA_BASE_URL
        self.base_url = str(configured_url or '').strip().rstrip('/')
        model = getattr(settings, 'ollama_embedding_model', '') or getattr(
            settings,
            'knowledge_ollama_embedding_model',
            '',
        )
        self.model = str(model or '').strip()
        timeout = getattr(settings, 'ollama_timeout_seconds', None)
        if timeout is None:
            timeout = getattr(
                settings,
                'knowledge_ollama_timeout_seconds',
                DEFAULT_OLLAMA_TIMEOUT_SECONDS,
            )
        self.timeout_seconds = float(timeout or DEFAULT_OLLAMA_TIMEOUT_SECONDS)
        self.dimensions = int(getattr(settings, 'knowledge_vector_size', 1024))
        self.batch_size = OLLAMA_BATCH_SIZE

    @property
    def endpoint(self) -> str:
        if self.base_url.endswith('/api/embed'):
            return self.base_url
        if self.base_url.endswith('/api'):
            return self.base_url + '/embed'
        return self.base_url + '/api/embed'

    def _require_config(self) -> None:
        if not self.base_url or not self.model:
            raise unavailable('请配置 OLLAMA_BASE_URL 和 OLLAMA_EMBEDDING_MODEL')

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        self._require_config()
        url = self.endpoint
        vectors: list[list[float]] = []
        try:
            for offset in range(0, len(texts), self.batch_size):
                batch = texts[offset:offset + self.batch_size]
                response = httpx.post(
                    url,
                    json={'model': self.model, 'input': batch},
                    headers={'Content-Type': 'application/json'},
                    timeout=self.timeout_seconds,
                )
                response.raise_for_status()
                payload = response.json()
                embeddings = payload.get('embeddings') if isinstance(payload, dict) else None
                if not isinstance(embeddings, list) or len(embeddings) != len(batch):
                    raise ValueError('embedding result count mismatch')
                for vector in embeddings:
                    vectors.append(_checked_vector(vector, self.dimensions))
        except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError) as error:
            logger.warning('Ollama Embedding 服务调用失败: %s', type(error).__name__)
            raise ApiError(502, EMBEDDING_ERROR_MESSAGE) from error
        return vectors


class OpenAICompatibleEmbeddingProvider(EmbeddingProvider):
    """OpenAI 兼容 /v1/embeddings 接口，保留原有批量与校验行为。"""

    def __init__(self, settings) -> None:
        self.url = str(getattr(settings, 'knowledge_embedding_api_url', '') or '').strip()
        self.token = str(getattr(settings, 'knowledge_embedding_api_token', '') or '')
        self.model = str(getattr(settings, 'knowledge_embedding_model', '') or '').strip()
        self.dimensions = int(getattr(settings, 'knowledge_vector_size', 1024))
        timeout = getattr(settings, 'knowledge_embedding_timeout_seconds', None)
        if not timeout:
            timeout = float(getattr(settings, 'qdrant_timeout_seconds', 5) or 5) * 6
        self.timeout_seconds = float(timeout)
        self.batch_size = OPENAI_COMPATIBLE_BATCH_SIZE

    def _require_config(self) -> None:
        if not self.url or not self.model:
            raise unavailable('请配置 KNOWLEDGE_EMBEDDING_API_URL 和 KNOWLEDGE_EMBEDDING_MODEL')

    def _headers(self) -> dict[str, str]:
        headers = {'Content-Type': 'application/json'}
        if self.token:
            headers['Authorization'] = 'Bearer ' + self.token
        return headers

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        self._require_config()
        vectors: list[list[float]] = []
        headers = self._headers()
        try:
            for offset in range(0, len(texts), self.batch_size):
                batch = texts[offset:offset + self.batch_size]
                response = httpx.post(
                    self.url,
                    json={'model': self.model, 'input': batch},
                    headers=headers,
                    timeout=self.timeout_seconds,
                )
                response.raise_for_status()
                payload = response.json()
                entries = sorted(
                    payload.get('data') or [],
                    key=lambda item: item.get('index', 0),
                )
                if len(entries) != len(batch):
                    raise ValueError('embedding result count mismatch')
                for entry in entries:
                    vectors.append(_checked_vector(entry.get('embedding'), self.dimensions))
        except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError) as error:
            logger.warning('Embedding 服务调用失败: %s', type(error).__name__)
            raise ApiError(502, EMBEDDING_ERROR_MESSAGE) from error
        return vectors


def create_embedding_provider(settings) -> EmbeddingProvider:
    """按配置创建对应的 Embedding Provider。"""
    name = str(getattr(settings, 'knowledge_embedding_provider', 'mock') or 'mock').strip().lower()
    if name == 'mock':
        return MockEmbeddingProvider(settings)
    if name == 'ollama':
        return OllamaEmbeddingProvider(settings)
    if name == 'openai_compatible':
        return OpenAICompatibleEmbeddingProvider(settings)
    raise unavailable('知识库 Embedding 模式配置不正确')


def get_embedding_provider(settings=None) -> EmbeddingProvider:
    return create_embedding_provider(settings if settings is not None else get_settings())


def embed_texts(texts: list[str], settings=None) -> list[list[float]]:
    if not texts:
        return []
    return get_embedding_provider(settings).embed_texts(texts)
