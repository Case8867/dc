"""数据库引擎与会话管理。开发默认 SQLite，生产可通过 DATABASE_URL 切换 MySQL。"""

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings


class Base(DeclarativeBase):
    pass


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def _build_engine(url: str) -> Engine:
    options: dict = {'pool_pre_ping': True}
    if url.startswith('sqlite'):
        options['connect_args'] = {'check_same_thread': False}
    else:
        options.update({'pool_recycle': 1800, 'pool_size': 10, 'max_overflow': 20})
    return create_engine(url, **options)


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = _build_engine(get_settings().database_url)
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(bind=get_engine(), expire_on_commit=False, autoflush=False)
    return _session_factory


def configure(url: str) -> None:
    """测试或运维切换数据库时重新构建引擎。"""
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = _build_engine(url)
    _session_factory = sessionmaker(bind=_engine, expire_on_commit=False, autoflush=False)


def create_all() -> None:
    from . import models  # noqa: F401  确保模型已注册

    Base.metadata.create_all(get_engine())


def get_db() -> Iterator[Session]:
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()
