from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache


class ConfigError(RuntimeError):
    pass


def _required(name: str) -> str:
    value = os.environ.get(name, '').strip()
    if not value:
        raise ConfigError('environment variable ' + name + ' is required')
    return value


def _int_env(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    value = int(raw)
    if value <= 0:
        raise ConfigError('environment variable ' + name + ' must be positive')
    return value


@dataclass(frozen=True)
class Settings:
    database_url: str
    admin_api_token: str
    media_signing_secret: str
    confirmation_ttl_seconds: int
    preview_url_ttl_seconds: int
    public_base_url: str

    @property
    def confirmation_ttl_days(self) -> float:
        return self.confirmation_ttl_seconds / 86400


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings(
        database_url=_required('DATABASE_URL'),
        admin_api_token=_required('ADMIN_API_TOKEN'),
        media_signing_secret=_required('MEDIA_SIGNING_SECRET'),
        confirmation_ttl_seconds=_int_env('CONFIRMATION_TTL_SECONDS', 7 * 24 * 3600),
        preview_url_ttl_seconds=_int_env('PREVIEW_URL_TTL_SECONDS', 3600),
        public_base_url=os.environ.get('PUBLIC_BASE_URL', '').rstrip('/'),
    )

