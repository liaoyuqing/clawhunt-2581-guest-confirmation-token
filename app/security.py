from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timezone

TOKEN_BYTES = 32
ITEM_KEYS = ('summary', 'chapters', 'cut_version')
ITEM_LABELS = {
    'summary': '节目介绍',
    'chapters': '章节',
    'cut_version': '剪辑版本',
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def issue_token() -> tuple[str, str]:
    token = secrets.token_urlsafe(TOKEN_BYTES)
    return token, token_hash(token)


def sign_preview(secret: str, cut_version_id: str, expires_at: int) -> str:
    message = cut_version_id + ':' + str(expires_at)
    return hmac.new(secret.encode('utf-8'), message.encode('utf-8'), hashlib.sha256).hexdigest()


def verify_preview(secret: str, cut_version_id: str, expires_at: int, signature: str) -> bool:
    return hmac.compare_digest(sign_preview(secret, cut_version_id, expires_at), signature)

