from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import (
    CutVersion,
    Episode,
    EpisodeChapter,
    EpisodeGuest,
    GuestConfirmation,
    StaffReminder,
)
from ..security import (
    ITEM_KEYS,
    ITEM_LABELS,
    PREVIEW_KEY_VERSION,
    issue_token,
    sign_preview,
    token_hash,
    utcnow,
)
from ..state_machine import IllegalTransition, fire


class ConfirmationError(Exception):
    status_code = 400
    code = 'confirmation_error'


class ConfirmationNotFound(ConfirmationError):
    status_code = 404
    code = 'confirmation_not_found'


class ConfirmationExpired(ConfirmationError):
    status_code = 410
    code = 'confirmation_expired'


class ConfirmationAlreadyResponded(ConfirmationError):
    status_code = 409
    code = 'already_responded'


class EpisodeNotConfirming(ConfirmationError):
    status_code = 409
    code = 'episode_not_confirming'


class InvalidSubmission(ConfirmationError):
    status_code = 422
    code = 'invalid_submission'


class IssueRejected(ConfirmationError):
    status_code = 409
    code = 'issue_rejected'


class ReissueRejected(ConfirmationError):
    status_code = 409
    code = 'reissue_rejected'


@dataclass
class IssuedConfirmation:
    confirmation: GuestConfirmation
    token: str | None


def _load_confirmation(db: Session, token: str) -> tuple[GuestConfirmation, EpisodeGuest, Episode]:
    if not token or len(token) < 20 or len(token) > 200:
        raise ConfirmationNotFound('confirmation token is not valid')
    stmt = (
        select(GuestConfirmation, EpisodeGuest, Episode)
        .join(
            EpisodeGuest,
            (EpisodeGuest.episode_id == GuestConfirmation.episode_id)
            & (EpisodeGuest.guest_id == GuestConfirmation.guest_id),
        )
        .join(Episode, Episode.id == GuestConfirmation.episode_id)
        .where(GuestConfirmation.token_hash == token_hash(token))
    )
    row = db.execute(stmt).first()
    if row is None:
        raise ConfirmationNotFound('confirmation token is not valid')
    confirmation, guest, episode = row
    if (
        confirmation.deleted_at is not None
        or guest.deleted_at is not None
        or episode.deleted_at is not None
    ):
        raise ConfirmationNotFound('confirmation token is not valid')
    return confirmation, guest, episode


def _expire(
    db: Session,
    confirmation: GuestConfirmation,
    episode: Episode,
    guest_name: str,
    now: datetime,
) -> None:
    confirmation.status = 'expired'
    if episode.status == 'guest_confirming':
        fire(
            db,
            episode,
            'confirmation_expired',
            comment='嘉宾 ' + guest_name + ' 的确认链接已到期，节目停留在待确认状态',
            payload={'confirmation_id': str(confirmation.id), 'guest_name': guest_name},
        )
        existing = db.scalar(
            select(StaffReminder).where(
                StaffReminder.confirmation_id == confirmation.id,
                StaffReminder.status == 'open',
            )
        )
        if existing is None:
            db.add(
                StaffReminder(
                    org_id=episode.org_id,
                    site_id=episode.site_id,
                    episode_id=episode.id,
                    confirmation_id=confirmation.id,
                    kind='guest_confirmation_expired',
                    message='嘉宾 ' + guest_name + ' 未在期限内确认，请重新发起确认',
                    status='open',
                )
            )
    db.flush()


def get_for_read(db: Session, token: str) -> tuple[GuestConfirmation, EpisodeGuest, Episode]:
    confirmation, guest, episode = _load_confirmation(db, token)
    now = utcnow()
    if confirmation.status == 'expired':
        raise ConfirmationExpired('confirmation token has expired')
    if confirmation.status == 'pending' and confirmation.expires_at <= now:
        _expire(db, confirmation, episode, guest.display_name, now)
        db.commit()
        raise ConfirmationExpired('confirmation token has expired')
    if confirmation.status == 'pending' and episode.status != 'guest_confirming':
        raise EpisodeNotConfirming('episode is no longer waiting for guest confirmation')
    return confirmation, guest, episode


def get_detail(
    db: Session,
    confirmation: GuestConfirmation,
    guest: EpisodeGuest,
    episode: Episode,
    base_url: str,
) -> dict:
    settings = get_settings()
    chapters = db.scalars(
        select(EpisodeChapter)
        .where(
            EpisodeChapter.episode_id == episode.id,
            EpisodeChapter.deleted_at.is_(None),
        )
        .order_by(EpisodeChapter.seq)
    ).all()
    cut = db.scalar(
        select(CutVersion)
        .where(CutVersion.episode_id == episode.id, CutVersion.deleted_at.is_(None))
        .order_by(CutVersion.created_at.desc())
        .limit(1)
    )
    preview_url = None
    preview_expires_at = None
    cut_payload = None
    if cut is not None:
        expires_at = int(utcnow().timestamp()) + settings.preview_url_ttl_seconds
        org_id = str(episode.org_id)
        signature = sign_preview(
            settings.media_signing_secret,
            org_id,
            str(cut.id),
            expires_at,
            PREVIEW_KEY_VERSION,
        )
        root = (base_url or settings.public_base_url).rstrip('/')
        preview_url = (
            root
            + '/media/cuts/'
            + str(cut.id)
            + '/preview?org='
            + org_id
            + '&ver='
            + PREVIEW_KEY_VERSION
            + '&exp='
            + str(expires_at)
            + '&sig='
            + signature
        )
        preview_expires_at = datetime.fromtimestamp(expires_at, tz=utcnow().tzinfo)
        cut_payload = {
            'cut_version_id': cut.id,
            'version_label': cut.version_label,
            'duration_ms': cut.duration_ms,
            'preview_url': preview_url,
            'preview_expires_at': preview_expires_at,
        }
    item_results = confirmation.item_results or {}
    items = [
        {
            'key': key,
            'label': ITEM_LABELS[key],
            'status': item_results.get(key, 'pending'),
        }
        for key in ITEM_KEYS
    ]
    return {
        'confirmation_id': confirmation.id,
        'status': confirmation.status,
        'expires_at': confirmation.expires_at,
        'responded_at': confirmation.responded_at,
        'comment': confirmation.comment,
        'items': items,
        'guest': {
            'guest_id': guest.guest_id,
            'display_name': guest.display_name,
            'role': guest.role,
        },
        'episode': {
            'episode_id': episode.id,
            'title': episode.title,
            'summary': episode.summary,
            'status': episode.status,
        },
        'chapters': [
            {
                'seq': chapter.seq,
                'title': chapter.title,
                'summary': chapter.summary,
                'start_ms': chapter.start_ms,
                'end_ms': chapter.end_ms,
            }
            for chapter in chapters
        ],
        'cut': cut_payload,
    }


def submit_response(
    db: Session,
    token: str,
    item_results: dict,
    comment: str | None,
) -> dict:
    confirmation, guest, episode = _load_confirmation(db, token)
    if confirmation.status in ('confirmed', 'changes_requested'):
        raise ConfirmationAlreadyResponded(
            'this confirmation token was already submitted with status ' + confirmation.status
        )
    if confirmation.status == 'expired':
        raise ConfirmationExpired('confirmation token has expired')
    now = utcnow()
    if confirmation.expires_at <= now:
        _expire(db, confirmation, episode, guest.display_name, now)
        db.commit()
        raise ConfirmationExpired('confirmation token has expired')
    if episode.status != 'guest_confirming':
        raise EpisodeNotConfirming('episode is no longer waiting for guest confirmation')

    normalized = {}
    for key in ITEM_KEYS:
        value = (item_results or {}).get(key, 'confirmed')
        if value not in ('confirmed', 'changes_requested'):
            raise InvalidSubmission('item ' + key + ' has an unsupported result')
        normalized[key] = value
    decision = 'changes_requested' if 'changes_requested' in normalized.values() else 'confirm'
    text = (comment or '').strip()
    if decision == 'changes_requested' and len(text) < 2:
        raise InvalidSubmission('comment is required when any item requests changes')

    confirmation.item_results = normalized
    confirmation.comment = text or None
    confirmation.responded_at = now
    confirmation.status = 'changes_requested' if decision == 'changes_requested' else 'confirmed'
    db.flush()

    all_confirmed = False
    if decision == 'confirm':
        remaining = db.scalar(
            select(func.count())
            .select_from(GuestConfirmation)
            .where(
                GuestConfirmation.episode_id == episode.id,
                GuestConfirmation.deleted_at.is_(None),
                GuestConfirmation.status != 'confirmed',
            )
        )
        all_confirmed = remaining == 0
        if all_confirmed and episode.status == 'guest_confirming':
            fire(
                db,
                episode,
                'guest_confirmed',
                actor_type='guest',
                actor_id=guest.guest_id,
                comment='全部嘉宾已确认',
                payload={'confirmation_id': str(confirmation.id)},
            )
    else:
        fire(
            db,
            episode,
            'guest_requested_changes',
            actor_type='guest',
            actor_id=guest.guest_id,
            comment=text,
            payload={
                'confirmation_id': str(confirmation.id),
                'guest_name': guest.display_name,
                'item_results': normalized,
            },
        )
    db.commit()
    return {
        'confirmation_id': confirmation.id,
        'status': confirmation.status,
        'decision': decision,
        'episode_status': episode.status,
        'responded_at': confirmation.responded_at,
        'all_guests_confirmed': all_confirmed,
    }


def issue_confirmations_for_episode(
    db: Session,
    episode: Episode,
    *,
    actor_id: uuid.UUID | None = None,
    ttl_seconds: int | None = None,
) -> list[IssuedConfirmation]:
    settings = get_settings()
    ttl = ttl_seconds or settings.confirmation_ttl_seconds
    if episode.status in ('ready', 'scheduled', 'published', 'archived'):
        raise IssueRejected('episode does not accept guest confirmations in status ' + episode.status)
    guests = db.scalars(
        select(EpisodeGuest)
        .where(
            EpisodeGuest.episode_id == episode.id,
            EpisodeGuest.role.in_(('guest', 'onstage')),
            EpisodeGuest.deleted_at.is_(None),
        )
        .order_by(EpisodeGuest.created_at, EpisodeGuest.id)
    ).all()
    if not guests:
        raise IssueRejected('episode has no guest or onstage participants')

    fresh_round = episode.status == 'draft'
    if fresh_round:
        fire(db, episode, 'send_guest_confirm', actor_type='staff', actor_id=actor_id)
    elif episode.status != 'guest_confirming':
        raise IssueRejected('episode is not in a status that accepts guest confirmations')

    now = utcnow()
    issued: list[IssuedConfirmation] = []
    for guest in guests:
        confirmation = db.scalar(
            select(GuestConfirmation).where(
                GuestConfirmation.episode_id == episode.id,
                GuestConfirmation.guest_id == guest.guest_id,
            )
        )
        if confirmation is None:
            token, digest = issue_token()
            confirmation = GuestConfirmation(
                org_id=episode.org_id,
                site_id=episode.site_id,
                episode_id=episode.id,
                guest_id=guest.guest_id,
                token_hash=digest,
                status='pending',
                expires_at=now + timedelta(seconds=ttl),
                last_token_issued_at=now,
            )
            db.add(confirmation)
            db.flush()
            issued.append(IssuedConfirmation(confirmation, token))
        elif fresh_round or confirmation.deleted_at is not None:
            token, digest = issue_token()
            confirmation.deleted_at = None
            confirmation.token_hash = digest
            confirmation.status = 'pending'
            confirmation.expires_at = now + timedelta(seconds=ttl)
            confirmation.item_results = None
            confirmation.comment = None
            confirmation.responded_at = None
            confirmation.last_token_issued_at = now
            confirmation.reissue_count = confirmation.reissue_count + 1
            db.flush()
            issued.append(IssuedConfirmation(confirmation, token))
        else:
            issued.append(IssuedConfirmation(confirmation, None))
    db.commit()
    return issued


def reissue_expired(
    db: Session,
    episode_id: uuid.UUID,
    guest_ids: list[uuid.UUID] | None = None,
) -> tuple[Episode, list[dict]]:
    settings = get_settings()
    episode = db.get(Episode, episode_id)
    if episode is None or episode.deleted_at is not None:
        raise ConfirmationNotFound('episode not found')
    if episode.status != 'guest_confirming':
        raise ReissueRejected('episode is not waiting for guest confirmation')
    stmt = (
        select(GuestConfirmation, EpisodeGuest)
        .join(
            EpisodeGuest,
            (EpisodeGuest.episode_id == GuestConfirmation.episode_id)
            & (EpisodeGuest.guest_id == GuestConfirmation.guest_id),
        )
        .where(
            GuestConfirmation.episode_id == episode.id,
            GuestConfirmation.status == 'expired',
            GuestConfirmation.deleted_at.is_(None),
        )
        .order_by(GuestConfirmation.created_at)
    )
    if guest_ids:
        stmt = stmt.where(GuestConfirmation.guest_id.in_(guest_ids))
    rows = db.execute(stmt).all()
    if not rows:
        raise ReissueRejected('no expired confirmations to reissue')

    now = utcnow()
    reissued: list[dict] = []
    for confirmation, guest in rows:
        token, digest = issue_token()
        confirmation.token_hash = digest
        confirmation.status = 'pending'
        confirmation.expires_at = now + timedelta(seconds=settings.confirmation_ttl_seconds)
        confirmation.item_results = None
        confirmation.comment = None
        confirmation.responded_at = None
        confirmation.reissue_count = confirmation.reissue_count + 1
        confirmation.last_token_issued_at = now
        reminders = db.scalars(
            select(StaffReminder).where(
                StaffReminder.confirmation_id == confirmation.id,
                StaffReminder.status == 'open',
            )
        ).all()
        for reminder in reminders:
            reminder.status = 'done'
            reminder.done_at = now
        reissued.append(
            {
                'confirmation_id': confirmation.id,
                'guest_id': guest.guest_id,
                'display_name': guest.display_name,
                'expires_at': confirmation.expires_at,
                'token': token,
            }
        )
    fire(
        db,
        episode,
        'confirmation_reissued',
        comment='重新发起 ' + str(len(reissued)) + ' 位嘉宾的确认',
        payload={'guest_ids': [str(item['guest_id']) for item in reissued]},
    )
    db.commit()
    return episode, reissued


def expire_overdue(db: Session, now: datetime | None = None) -> list[dict]:
    now = now or utcnow()
    stmt = (
        select(GuestConfirmation, Episode, EpisodeGuest)
        .join(Episode, Episode.id == GuestConfirmation.episode_id)
        .join(
            EpisodeGuest,
            (EpisodeGuest.episode_id == GuestConfirmation.episode_id)
            & (EpisodeGuest.guest_id == GuestConfirmation.guest_id),
        )
        .where(
            GuestConfirmation.status == 'pending',
            GuestConfirmation.expires_at <= now,
            GuestConfirmation.deleted_at.is_(None),
            Episode.deleted_at.is_(None),
        )
        .order_by(GuestConfirmation.expires_at)
    )
    expired: list[dict] = []
    for confirmation, episode, guest in db.execute(stmt).all():
        _expire(db, confirmation, episode, guest.display_name, now)
        expired.append(
            {
                'confirmation_id': str(confirmation.id),
                'episode_id': str(episode.id),
                'guest_id': str(guest.guest_id),
                'expires_at': confirmation.expires_at.isoformat(),
            }
        )
    db.commit()
    return expired
