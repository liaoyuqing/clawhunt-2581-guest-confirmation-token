'''guest confirmation tables

Revision ID: 0001_guest_confirmations
Revises:
Create Date: 2026-12-06
'''
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0001_guest_confirmations'
down_revision = None
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
JSONB = postgresql.JSONB


def _entity_columns() -> list:
    return [
        sa.Column('id', UUID, primary_key=True),
        sa.Column('org_id', UUID, nullable=False),
        sa.Column('site_id', UUID, nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('created_by', UUID, nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        'podcast_episodes',
        *_entity_columns(),
        sa.Column('title', sa.String(200), nullable=False),
        sa.Column('summary', sa.Text(), nullable=False),
        sa.Column('status', sa.String(32), server_default='draft', nullable=False),
        sa.Column('staff_owner_id', UUID, nullable=True),
        sa.CheckConstraint(
            "status in ('draft', 'guest_confirming', 'ready', 'scheduled', 'published', 'archived')",
            name='ck_podcast_episodes_status',
        ),
    )
    op.create_index('ix_podcast_episodes_org_id', 'podcast_episodes', ['org_id'])
    op.create_index('ix_podcast_episodes_site_id', 'podcast_episodes', ['site_id'])
    op.create_index('ix_podcast_episodes_status', 'podcast_episodes', ['status'])

    op.create_table(
        'podcast_episode_guests',
        *_entity_columns(),
        sa.Column('episode_id', UUID, sa.ForeignKey('podcast_episodes.id', ondelete='CASCADE'), nullable=False),
        sa.Column('guest_id', UUID, nullable=False),
        sa.Column('display_name', sa.String(80), nullable=False),
        sa.Column('role', sa.String(16), nullable=False),
        sa.UniqueConstraint('episode_id', 'guest_id', name='uq_episode_guest'),
        sa.CheckConstraint("role in ('guest', 'onstage', 'host')", name='ck_episode_guest_role'),
    )
    op.create_index('ix_podcast_episode_guests_org_id', 'podcast_episode_guests', ['org_id'])
    op.create_index('ix_podcast_episode_guests_site_id', 'podcast_episode_guests', ['site_id'])
    op.create_index('ix_podcast_episode_guests_episode_id', 'podcast_episode_guests', ['episode_id'])
    op.create_index('ix_podcast_episode_guests_guest_id', 'podcast_episode_guests', ['guest_id'])

    op.create_table(
        'podcast_chapters',
        *_entity_columns(),
        sa.Column('episode_id', UUID, sa.ForeignKey('podcast_episodes.id', ondelete='CASCADE'), nullable=False),
        sa.Column('seq', sa.Integer(), nullable=False),
        sa.Column('title', sa.String(120), nullable=False),
        sa.Column('summary', sa.Text(), nullable=False),
        sa.Column('start_ms', sa.Integer(), nullable=False),
        sa.Column('end_ms', sa.Integer(), nullable=False),
        sa.UniqueConstraint('episode_id', 'seq', name='uq_episode_chapter_seq'),
    )
    op.create_index('ix_podcast_chapters_org_id', 'podcast_chapters', ['org_id'])
    op.create_index('ix_podcast_chapters_site_id', 'podcast_chapters', ['site_id'])
    op.create_index('ix_podcast_chapters_episode_id', 'podcast_chapters', ['episode_id'])

    op.create_table(
        'podcast_cut_versions',
        *_entity_columns(),
        sa.Column('episode_id', UUID, sa.ForeignKey('podcast_episodes.id', ondelete='CASCADE'), nullable=False),
        sa.Column('version_label', sa.String(40), nullable=False),
        sa.Column('duration_ms', sa.Integer(), nullable=False),
        sa.Column('media_key', sa.String(200), nullable=False),
        sa.UniqueConstraint('episode_id', 'version_label', name='uq_episode_cut_label'),
    )
    op.create_index('ix_podcast_cut_versions_org_id', 'podcast_cut_versions', ['org_id'])
    op.create_index('ix_podcast_cut_versions_site_id', 'podcast_cut_versions', ['site_id'])
    op.create_index('ix_podcast_cut_versions_episode_id', 'podcast_cut_versions', ['episode_id'])

    op.create_table(
        'guest_confirmations',
        *_entity_columns(),
        sa.Column('episode_id', UUID, sa.ForeignKey('podcast_episodes.id', ondelete='CASCADE'), nullable=False),
        sa.Column('guest_id', UUID, nullable=False),
        sa.Column('token_hash', sa.String(64), nullable=False),
        sa.Column('status', sa.String(24), server_default='pending', nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('item_results', JSONB, nullable=True),
        sa.Column('comment', sa.Text(), nullable=True),
        sa.Column('responded_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('reissue_count', sa.Integer(), server_default='0', nullable=False),
        sa.Column('last_token_issued_at', sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint('episode_id', 'guest_id', name='uq_guest_confirmation_episode_guest'),
        sa.CheckConstraint(
            "status in ('pending', 'confirmed', 'changes_requested', 'expired')",
            name='ck_guest_confirmations_status',
        ),
    )
    op.create_index('ix_guest_confirmations_org_id', 'guest_confirmations', ['org_id'])
    op.create_index('ix_guest_confirmations_site_id', 'guest_confirmations', ['site_id'])
    op.create_index('ix_guest_confirmations_episode_id', 'guest_confirmations', ['episode_id'])
    op.create_index('ix_guest_confirmations_guest_id', 'guest_confirmations', ['guest_id'])
    op.create_index('ix_guest_confirmations_status', 'guest_confirmations', ['status'])
    op.create_index('ix_guest_confirmations_expires_at', 'guest_confirmations', ['expires_at'])
    op.create_index(
        'ix_guest_confirmations_token_hash',
        'guest_confirmations',
        ['token_hash'],
        unique=True,
    )

    op.create_table(
        'podcast_episode_flow_logs',
        *_entity_columns(),
        sa.Column('episode_id', UUID, sa.ForeignKey('podcast_episodes.id', ondelete='CASCADE'), nullable=False),
        sa.Column('from_status', sa.String(32), nullable=False),
        sa.Column('to_status', sa.String(32), nullable=False),
        sa.Column('trigger', sa.String(40), nullable=False),
        sa.Column('comment', sa.Text(), nullable=True),
        sa.Column('actor_type', sa.String(16), server_default='system', nullable=False),
        sa.Column('actor_id', UUID, nullable=True),
        sa.Column('payload', JSONB, nullable=True),
    )
    op.create_index('ix_podcast_episode_flow_logs_org_id', 'podcast_episode_flow_logs', ['org_id'])
    op.create_index('ix_podcast_episode_flow_logs_site_id', 'podcast_episode_flow_logs', ['site_id'])
    op.create_index('ix_podcast_episode_flow_logs_episode_id', 'podcast_episode_flow_logs', ['episode_id'])
    op.create_index('ix_podcast_episode_flow_logs_trigger', 'podcast_episode_flow_logs', ['trigger'])

    op.create_table(
        'podcast_staff_reminders',
        *_entity_columns(),
        sa.Column('episode_id', UUID, sa.ForeignKey('podcast_episodes.id', ondelete='CASCADE'), nullable=False),
        sa.Column('confirmation_id', UUID, sa.ForeignKey('guest_confirmations.id', ondelete='SET NULL'), nullable=True),
        sa.Column('kind', sa.String(40), nullable=False),
        sa.Column('message', sa.Text(), nullable=False),
        sa.Column('status', sa.String(16), server_default='open', nullable=False),
        sa.Column('done_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status in ('open', 'done')", name='ck_staff_reminders_status'),
    )
    op.create_index('ix_podcast_staff_reminders_org_id', 'podcast_staff_reminders', ['org_id'])
    op.create_index('ix_podcast_staff_reminders_site_id', 'podcast_staff_reminders', ['site_id'])
    op.create_index('ix_podcast_staff_reminders_episode_id', 'podcast_staff_reminders', ['episode_id'])
    op.create_index('ix_podcast_staff_reminders_status', 'podcast_staff_reminders', ['status'])


def downgrade() -> None:
    op.drop_table('podcast_staff_reminders')
    op.drop_table('podcast_episode_flow_logs')
    op.drop_table('guest_confirmations')
    op.drop_table('podcast_cut_versions')
    op.drop_table('podcast_chapters')
    op.drop_table('podcast_episode_guests')
    op.drop_table('podcast_episodes')

