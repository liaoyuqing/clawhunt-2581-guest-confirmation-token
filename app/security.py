from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timezone

TOKEN_BYTES = 32
PREVIEW_KEY_VERSION = 'v1'
SUPPORTED_PREVIEW_KEY_VERSIONS = (PREVIEW_KEY_VERSION,)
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


def _org_preview_key(secret: str, org_id: str, key_version: str) -> bytes:
    material = ('preview-key|' + key_version + '|' + org_id).encode('utf-8')
    return hmac.new(secret.encode('utf-8'), material, hashlib.sha256).digest()


def preview_payload(org_id: str, cut_version_id: str, expires_at: int, key_version: str) -> str:
    return '|'.join((key_version, org_id, cut_version_id, str(expires_at)))


def sign_preview(
    secret: str,
    org_id: str,
    cut_version_id: str,
    expires_at: int,
    key_version: str = PREVIEW_KEY_VERSION,
) -> str:
    """Sign a preview token bound to one tenant and one cut.

    A per-tenant subkey is derived from the master secret, so a signature made
    for one org cannot be replayed against another org's resources even if the
    raw master secret were shared across deployment units.
    """
    key = _org_preview_key(secret, org_id, key_version)
    message = preview_payload(org_id, cut_version_id, expires_at, key_version)
    return hmac.new(key, message.encode('utf-8'), hashlib.sha256).hexdigest()


def verify_preview(
    secret: str,
    org_id: str,
    cut_version_id: str,
    expires_at: int,
    signature: str,
    key_version: str = PREVIEW_KEY_VERSION,
) -> bool:
    if key_version not in SUPPORTED_PREVIEW_KEY_VERSIONS:
        return False
    expected = sign_preview(secret, org_id, cut_version_id, expires_at, key_version)
    return hmac.compare_digest(expected, signature)
