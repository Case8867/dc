"""运行时配置。所有外部服务默认使用本机模拟实现，配置真实凭证后自动切换。"""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / 'data'


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / '.env',
        env_file_encoding='utf-8',
        extra='ignore',
        case_sensitive=False,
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

    @model_validator(mode='after')
    def fill_paths(self) -> 'Settings':
        if not self.database_url.strip():
            self.database_url = f"sqlite:///{(DATA_DIR / 'ancheng.db').as_posix()}"
        if not self.record_storage_dir.strip():
            self.record_storage_dir = str(DATA_DIR / 'records')
        return self

    def prepare_directories(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        Path(self.record_storage_dir).mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.prepare_directories()
    return settings
