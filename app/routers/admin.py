from __future__ import annotations

import hmac
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import get_db
from ..models import Episode, EpisodeGuest, GuestConfirmation
from ..schemas import AdminConfirmationList, ReissueOut, ReissueRequest
from ..services import confirmations as service

router = APIRouter(prefix='/api/admin/podcast', tags=['admin-confirmations'])


def require_admin(x_admin_token: str = Header(default='', alias='X-Admin-Token')) -> None:
    settings = get_settings()
    provided = (x_admin_token or '').encode('utf-8')
    expected = settings.admin_api_token.encode('utf-8')
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(
            status_code=401,
            detail={'code': 'unauthorized', 'message': 'valid admin token is required'},
        )


def _http_error(exc: service.ConfirmationError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code,
        detail={'code': exc.code, 'message': str(exc)},
    )


@router.get(
    '/episodes/{episode_id}/confirmations',
    response_model=AdminConfirmationList,
    dependencies=[Depends(require_admin)],
)
def list_confirmations(episode_id: uuid.UUID, db: Session = Depends(get_db)):
    episode = db.get(Episode, episode_id)
    if episode is None or episode.deleted_at is not None:
        raise HTTPException(404, detail={'code': 'episode_not_found', 'message': 'episode not found'})
    rows = db.execute(
        select(GuestConfirmation, EpisodeGuest)
        .join(
            EpisodeGuest,
            (EpisodeGuest.episode_id == GuestConfirmation.episode_id)
            & (EpisodeGuest.guest_id == GuestConfirmation.guest_id),
        )
        .where(
            GuestConfirmation.episode_id == episode.id,
            GuestConfirmation.deleted_at.is_(None),
        )
        .order_by(GuestConfirmation.created_at),
    ).all()
    return {
        'episode_id': episode.id,
        'status': episode.status,
        'confirmations': [
            {
                'confirmation_id': confirmation.id,
                'guest_id': guest.guest_id,
                'display_name': guest.display_name,
                'role': guest.role,
                'status': confirmation.status,
                'expires_at': confirmation.expires_at,
                'responded_at': confirmation.responded_at,
                'reissue_count': confirmation.reissue_count,
            }
            for confirmation, guest in rows
        ],
    }


@router.post(
    '/episodes/{episode_id}/confirmations/reissue',
    response_model=ReissueOut,
    dependencies=[Depends(require_admin)],
)
def reissue_confirmations(
    episode_id: uuid.UUID,
    request: Request,
    body: ReissueRequest | None = None,
    db: Session = Depends(get_db),
):
    guest_ids = body.guest_ids if body is not None else None
    try:
        episode, items = service.reissue_expired(db, episode_id, guest_ids)
    except service.ConfirmationError as exc:
        raise _http_error(exc) from exc
    base_url = get_settings().public_base_url or str(request.base_url).rstrip('/')
    confirmations = [
        {
            'confirmation_id': item['confirmation_id'],
            'guest_id': item['guest_id'],
            'display_name': item['display_name'],
            'expires_at': item['expires_at'],
            'confirmation_url': base_url + '/api/mini/podcast/confirmations/' + item['token'],
        }
        for item in items
    ]
    return {
        'episode_id': episode.id,
        'reissued_count': len(confirmations),
        'confirmations': confirmations,
    }
