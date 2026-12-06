from __future__ import annotations

import time
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import get_db
from ..models import CutVersion, Episode
from ..security import SUPPORTED_PREVIEW_KEY_VERSIONS, verify_preview

router = APIRouter(prefix='/media', tags=['media'])


@router.get('/cuts/{cut_version_id}/preview')
def preview_cut(
    cut_version_id: uuid.UUID,
    org: uuid.UUID,
    ver: str,
    exp: int,
    sig: str,
    db: Session = Depends(get_db),
):
    settings = get_settings()
    if ver not in SUPPORTED_PREVIEW_KEY_VERSIONS:
        raise HTTPException(
            status_code=403,
            detail={'code': 'invalid_signature', 'message': 'preview link signature is invalid'},
        )
    if exp < int(time.time()):
        raise HTTPException(
            status_code=410,
            detail={'code': 'preview_link_expired', 'message': 'preview link has expired'},
        )
    if not verify_preview(
        settings.media_signing_secret, str(org), str(cut_version_id), exp, sig, ver
    ):
        raise HTTPException(
            status_code=403,
            detail={'code': 'invalid_signature', 'message': 'preview link signature is invalid'},
        )
    cut = db.get(CutVersion, cut_version_id)
    if cut is None or cut.deleted_at is not None:
        raise HTTPException(
            status_code=404,
            detail={'code': 'cut_version_not_found', 'message': 'cut version not found'},
        )
    episode = db.get(Episode, cut.episode_id)
    if episode is None or episode.deleted_at is not None:
        raise HTTPException(
            status_code=404,
            detail={'code': 'cut_version_not_found', 'message': 'cut version not found'},
        )
    if str(cut.org_id) != str(org) or str(episode.org_id) != str(org):
        raise HTTPException(
            status_code=403,
            detail={
                'code': 'cross_tenant_preview',
                'message': 'preview token was issued for another organization',
            },
        )
    return {
        'cut_version_id': cut.id,
        'version_label': cut.version_label,
        'duration_ms': cut.duration_ms,
        'media_key': cut.media_key,
        'expires_at': exp,
        'delivery': 'signed metadata; audio bytes are served by the media gateway',
    }
