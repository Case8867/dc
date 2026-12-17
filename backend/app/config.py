"""运行时配置。所有外部服务默认使用本机模拟实现，配置真实凭证后自动切换。"""

from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / 'data'


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / '.env',
        env_file_encoding='utf-8',
        extra='ignore',
        case_sensitive=False,
        populate_by_name=True,
    )

    app_name: str = '安程医伴后端'
    api_prefix: str = '/api/v1'
    public_base_url: str = 'http://127.0.0.1:8000'

    database_url: str = ''
    auto_create_schema: bool = True
    seed_demo_data: bool = True

    session_ttl_hours: int = 720
    sms_code_ttl_seconds: int = 300
    sms_resend_seconds: int = 60
    sms_max_attempts: int = 5
    mock_sms_code: str = '123456'

    sms_provider: str = 'mock'
    sms_webhook_url: str = ''
    sms_webhook_token: str = ''

    wechat_provider: str = 'mock'
    wechat_app_id: str = ''
    wechat_app_secret: str = ''

    # mock: fixed local reply; http: legacy {messages}->{reply} gateway;
    # openai_compatible: OpenAI Chat Completions-compatible endpoint.
    agent_provider: str = 'mock'
    agent_api_url: str = ''
    agent_api_token: str = ''
    agent_model: str = ''
    agent_temperature: float = Field(default=0.2, ge=0, le=2)
    agent_max_tokens: int = Field(default=1200, ge=1, le=8192)
    agent_timeout_seconds: float = 30.0

    map_provider: str = 'mock'
    map_api_key: str = ''

    phone_lookup_secret: str = 'dev-phone-lookup-secret-change-me'
    binding_invite_ttl_minutes: int = 15

    record_storage_dir: str = str(DATA_DIR / 'records')
    record_max_bytes: int = 10 * 1024 * 1024
    record_url_ttl_seconds: int = 300

    # 公共知识库：管理接口使用独立服务端密钥，不复用普通用户/陪诊师角色。
    knowledge_admin_token: str = ''
    knowledge_storage_dir: str = str(DATA_DIR / 'knowledge')
    knowledge_max_file_bytes: int = Field(default=15 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024)
    knowledge_chunk_size: int = Field(default=700, ge=200, le=2000)
    knowledge_chunk_overlap: int = Field(default=100, ge=0, le=500)
    # mock / ollama / openai_compatible
    knowledge_embedding_provider: str = 'mock'
    knowledge_embedding_api_url: str = ''
    knowledge_embedding_api_token: str = ''
    knowledge_embedding_model: str = ''
    # 本地 Ollama Embedding：POST {ollama_base_url}/api/embed
    ollama_base_url: str = Field(
        default='http://127.0.0.1:11434',
        validation_alias=AliasChoices('OLLAMA_BASE_URL', 'KNOWLEDGE_OLLAMA_BASE_URL'),
    )
    ollama_embedding_model: str = Field(
        default='',
        validation_alias=AliasChoices(
            'OLLAMA_EMBEDDING_MODEL',
            'KNOWLEDGE_OLLAMA_EMBEDDING_MODEL',
        ),
    )
    ollama_timeout_seconds: float = Field(
        default=60.0,
        gt=0,
        le=600,
        validation_alias=AliasChoices('OLLAMA_TIMEOUT_SECONDS', 'KNOWLEDGE_OLLAMA_TIMEOUT_SECONDS'),
    )
    knowledge_vector_size: int = Field(default=1024, ge=64, le=4096)
    qdrant_url: str = 'http://127.0.0.1:6333'
    qdrant_api_key: str = ''
    qdrant_collection: str = 'ancheng_knowledge'
    qdrant_timeout_seconds: float = 5.0

    @model_validator(mode='after')
    def fill_paths(self) -> 'Settings':
        if not self.database_url.strip():
            self.database_url = f"sqlite:///{(DATA_DIR / 'ancheng.db').as_posix()}"
        if not self.record_storage_dir.strip():
            self.record_storage_dir = str(DATA_DIR / 'records')
        if not self.knowledge_storage_dir.strip():
            self.knowledge_storage_dir = str(DATA_DIR / 'knowledge')
        if self.knowledge_chunk_overlap >= self.knowledge_chunk_size:
            raise ValueError('KNOWLEDGE_CHUNK_OVERLAP must be smaller than KNOWLEDGE_CHUNK_SIZE')
        provider = (self.knowledge_embedding_provider or 'mock').strip().lower()
        if provider not in {'mock', 'ollama', 'openai_compatible'}:
            raise ValueError(
                'KNOWLEDGE_EMBEDDING_PROVIDER must be mock, ollama or openai_compatible'
            )
        self.knowledge_embedding_provider = provider
        self.ollama_base_url = self.ollama_base_url.strip()
        self.ollama_embedding_model = self.ollama_embedding_model.strip()
        return self

    def prepare_directories(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        Path(self.record_storage_dir).mkdir(parents=True, exist_ok=True)
        Path(self.knowledge_storage_dir).mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.prepare_directories()
    return settings
