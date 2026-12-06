from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from .config import get_settings

_engine = None
_session_factory = None


def get_engine():
    global _engine
    if _engine is None:
        settings = get_settings()
        if settings.database_url.startswith('sqlite'):
            options = {
                'pool_pre_ping': True,
                'connect_args': {'check_same_thread': False},
            }
            if ':memory:' in settings.database_url:
                options['poolclass'] = StaticPool
            else:
                options['pool_size'] = 1
                options['max_overflow'] = 0
            _engine = create_engine(settings.database_url, **options)
        else:
            _engine = create_engine(
                settings.database_url, pool_pre_ping=True, pool_size=5, max_overflow=10
            )
    return _engine


def get_session_factory():
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(bind=get_engine(), expire_on_commit=False, autoflush=False)
    return _session_factory


def get_db() -> Iterator[Session]:
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()
