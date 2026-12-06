from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB as PG_JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

# Portable column types: PostgreSQL keeps native UUID / JSONB, while SQLite
# (used by the offline test mode) gets CHAR(32) UUIDs and JSON text.
UUID = Uuid
JSONB = JSON().with_variant(PG_JSONB(), 'postgresql')


class UTCDateTime(TypeDecorator):
    """Timezone-aware UTC datetimes on every backend.

    PostgreSQL uses TIMESTAMPTZ. SQLite has no timezone type, so values are
    stored as ISO-8601 strings with an explicit +00:00 offset and loaded back
    as aware datetimes; this keeps expiry comparisons identical on both.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == 'sqlite':
            return dialect.type_descriptor(String(40))
        return dialect.type_descriptor(DateTime(timezone=True))

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        value = value.astimezone(timezone.utc)
        if dialect.name == 'sqlite':
            return value.isoformat(timespec='microseconds')
        return value

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if dialect.name == 'sqlite':
            text = str(value).replace('Z', '+00:00')
            return datetime.fromisoformat(text)
        return value


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class EntityMixin:
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=_utcnow, server_default=func.now(), nullable=False
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=_utcnow, server_default=func.now(), onupdate=_utcnow, nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


EPISODE_STATUSES = (
    'draft',
    'guest_confirming',
    'ready',
    'scheduled',
    'published',
    'archived',
)
GUEST_ROLES = ('guest', 'onstage', 'host')
CONFIRMATION_STATUSES = ('pending', 'confirmed', 'changes_requested', 'expired')


class Episode(EntityMixin, Base):
    __tablename__ = 'podcast_episodes'
    __table_args__ = (
        CheckConstraint(
            "status in ('draft', 'guest_confirming', 'ready', 'scheduled', 'published', 'archived')",
            name='ck_podcast_episodes_status',
        ),
    )

    title: Mapped[str] = mapped_column(String(200), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default='')
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default='draft', server_default='draft', index=True
    )
    staff_owner_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)


class EpisodeGuest(EntityMixin, Base):
    __tablename__ = 'podcast_episode_guests'
    __table_args__ = (
        UniqueConstraint('episode_id', 'guest_id', name='uq_episode_guest'),
        CheckConstraint("role in ('guest', 'onstage', 'host')", name='ck_episode_guest_role'),
    )

    episode_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey('podcast_episodes.id', ondelete='CASCADE'), nullable=False, index=True
    )
    guest_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(80), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)


class EpisodeChapter(EntityMixin, Base):
    __tablename__ = 'podcast_chapters'
    __table_args__ = (UniqueConstraint('episode_id', 'seq', name='uq_episode_chapter_seq'),)

    episode_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey('podcast_episodes.id', ondelete='CASCADE'), nullable=False, index=True
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default='')
    start_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    end_ms: Mapped[int] = mapped_column(Integer, nullable=False)


class CutVersion(EntityMixin, Base):
    __tablename__ = 'podcast_cut_versions'
    __table_args__ = (UniqueConstraint('episode_id', 'version_label', name='uq_episode_cut_label'),)

    episode_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey('podcast_episodes.id', ondelete='CASCADE'), nullable=False, index=True
    )
    version_label: Mapped[str] = mapped_column(String(40), nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    media_key: Mapped[str] = mapped_column(String(200), nullable=False)


class GuestConfirmation(EntityMixin, Base):
    __tablename__ = 'guest_confirmations'
    __table_args__ = (
        UniqueConstraint('episode_id', 'guest_id', name='uq_guest_confirmation_episode_guest'),
        CheckConstraint(
            "status in ('pending', 'confirmed', 'changes_requested', 'expired')",
            name='ck_guest_confirmations_status',
        ),
    )

    episode_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey('podcast_episodes.id', ondelete='CASCADE'), nullable=False, index=True
    )
    guest_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default='pending', server_default='pending', index=True
    )
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, index=True)
    item_results: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    responded_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    reissue_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default='0')
    last_token_issued_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class EpisodeFlowLog(EntityMixin, Base):
    __tablename__ = 'podcast_episode_flow_logs'

    episode_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey('podcast_episodes.id', ondelete='CASCADE'), nullable=False, index=True
    )
    from_status: Mapped[str] = mapped_column(String(32), nullable=False)
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    trigger: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_type: Mapped[str] = mapped_column(String(16), nullable=False, default='system', server_default='system')
    actor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    payload: Mapped[dict | None] = mapped_column(JSONB, nullable=True)


class StaffReminder(EntityMixin, Base):
    __tablename__ = 'podcast_staff_reminders'
    __table_args__ = (
        CheckConstraint("status in ('open', 'done')", name='ck_staff_reminders_status'),
    )

    episode_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey('podcast_episodes.id', ondelete='CASCADE'), nullable=False, index=True
    )
    confirmation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey('guest_confirmations.id', ondelete='SET NULL'), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default='open', server_default='open', index=True
    )
    done_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
