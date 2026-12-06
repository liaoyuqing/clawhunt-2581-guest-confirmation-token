from __future__ import annotations

import json
import os
import shutil
import tempfile
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import text
from starlette.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
TEST_DSN = os.environ.get('TEST_DATABASE_URL', '').strip()

# Two supported test modes, both driven by the same Alembic migration:
# - real database mode: TEST_DATABASE_URL set (PostgreSQL 16)
# - offline mode: no TEST_DATABASE_URL, temporary SQLite file
# The schema is never built from Base.metadata; alembic upgrade head runs in both.
SQLITE_TMP_DIR = None
if TEST_DSN:
    DATABASE_MODE = 'postgresql'
    os.environ['DATABASE_URL'] = TEST_DSN
else:
    DATABASE_MODE = 'sqlite'
    SQLITE_TMP_DIR = tempfile.mkdtemp(prefix='clawhunt-2581-sqlite-')
    SQLITE_PATH = Path(SQLITE_TMP_DIR) / 'offline.db'
    os.environ['DATABASE_URL'] = 'sqlite+pysqlite:///' + SQLITE_PATH.as_posix()

os.environ.setdefault('ADMIN_API_TOKEN', 'test-admin-token')
os.environ.setdefault('MEDIA_SIGNING_SECRET', 'test-media-signing-secret')
os.environ.setdefault('CONFIRMATION_TTL_SECONDS', '604800')
os.environ.setdefault('PREVIEW_URL_TTL_SECONDS', '3600')
os.environ.setdefault('PUBLIC_BASE_URL', '')

from app.database import get_engine, get_session_factory  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    Base,
    CutVersion,
    Episode,
    EpisodeChapter,
    EpisodeGuest,
)
from app.services import confirmations as service  # noqa: E402

engine = get_engine()
SessionLocal = get_session_factory()

TABLES = (
    'podcast_episode_flow_logs',
    'podcast_staff_reminders',
    'guest_confirmations',
    'podcast_chapters',
    'podcast_cut_versions',
    'podcast_episode_guests',
    'podcast_episodes',
)

OBSERVATIONS = ROOT / 'evidence' / 'ac-observations.jsonl'
RESULTS = []


def _reset_postgres_schema() -> None:
    import psycopg2

    raw = TEST_DSN.replace('+psycopg2', '')
    connection = psycopg2.connect(raw)
    connection.autocommit = True
    with connection.cursor() as cursor:
        cursor.execute('drop schema if exists public cascade')
        cursor.execute('create schema public')
    connection.close()


@pytest.fixture(scope='session', autouse=True)
def database_schema():
    from alembic import command
    from alembic.config import Config

    config = Config(str(ROOT / 'alembic.ini'))
    config.set_main_option('script_location', str(ROOT / 'alembic'))
    if DATABASE_MODE == 'postgresql':
        _reset_postgres_schema()
    command.upgrade(config, 'head')
    yield
    if DATABASE_MODE == 'sqlite':
        engine.dispose()
        if SQLITE_TMP_DIR:
            shutil.rmtree(SQLITE_TMP_DIR, ignore_errors=True)


@pytest.fixture(scope='session', autouse=True)
def evidence_files():
    OBSERVATIONS.parent.mkdir(parents=True, exist_ok=True)
    OBSERVATIONS.write_text('', encoding='utf-8')
    yield


@pytest.fixture(autouse=True)
def clean_tables(database_schema):
    with engine.begin() as connection:
        if DATABASE_MODE == 'postgresql':
            connection.execute(text('truncate table ' + ', '.join(TABLES) + ' restart identity cascade'))
        else:
            for table in reversed(Base.metadata.sorted_tables):
                connection.execute(table.delete())
    yield


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def ac_record(request):
    def _record(ac: str, item: str, expected, observed, note: str = '') -> None:
        line = {
            'ac': ac,
            'item': item,
            'expected': expected,
            'observed': observed,
            'test': request.node.nodeid,
            'note': note,
        }
        with OBSERVATIONS.open('a', encoding='utf-8') as handle:
            handle.write(json.dumps(line, ensure_ascii=False) + '\n')

    return _record


@pytest.fixture()
def round_data(db):
    org_id = uuid.uuid4()
    site_id = uuid.uuid4()
    episode = Episode(
        org_id=org_id,
        site_id=site_id,
        title='第 12 期：园区里的产业链',
        summary='与两位嘉宾聊产业园区如何把上下游企业接在一起，包含 3 个实战案例。',
        status='draft',
        staff_owner_id=uuid.uuid4(),
    )
    db.add(episode)
    db.flush()
    guest_specs = (
        ('林知远', 'guest'),
        ('许南乔', 'onstage'),
        ('主持人周衡', 'host'),
    )
    guests = []
    for display_name, role in guest_specs:
        row = EpisodeGuest(
            org_id=org_id,
            site_id=site_id,
            episode_id=episode.id,
            guest_id=uuid.uuid4(),
            display_name=display_name,
            role=role,
        )
        db.add(row)
        guests.append(row)
    db.add_all(
        [
            EpisodeChapter(
                org_id=org_id,
                site_id=site_id,
                episode_id=episode.id,
                seq=1,
                title='开场与嘉宾介绍',
                summary='主持人介绍两位嘉宾与本期主题。',
                start_ms=0,
                end_ms=180000,
            ),
            EpisodeChapter(
                org_id=org_id,
                site_id=site_id,
                episode_id=episode.id,
                seq=2,
                title='园区如何做资源对接',
                summary='两位嘉宾分别讲一个企业对接案例。',
                start_ms=180000,
                end_ms=900000,
            ),
        ]
    )
    cut = CutVersion(
        org_id=org_id,
        site_id=site_id,
        episode_id=episode.id,
        version_label='v1',
        duration_ms=1500000,
        media_key='podcast/2581/episode-12-cut-v1.mp3',
    )
    db.add(cut)
    db.commit()

    issued = service.issue_confirmations_for_episode(db, episode)
    token_by_guest = {item.confirmation.guest_id: item.token for item in issued}
    guest_payload = []
    for row in guests:
        guest_payload.append(
            {
                'guest_id': row.guest_id,
                'display_name': row.display_name,
                'role': row.role,
                'token': token_by_guest.get(row.guest_id),
                'confirmation_id': next(
                    (item.confirmation.id for item in issued if item.confirmation.guest_id == row.guest_id),
                    None,
                ),
            }
        )
    return SimpleNamespace(
        episode_id=episode.id,
        org_id=org_id,
        site_id=site_id,
        episode=episode,
        guests=guest_payload,
        host=guest_payload[2],
        cut=cut,
    )


@pytest.hookimpl(trylast=True)
def pytest_runtest_logreport(report):
    if report.when == 'call':
        RESULTS.append(
            {
                'nodeid': report.nodeid,
                'outcome': report.outcome,
                'duration_seconds': round(report.duration, 3),
            }
        )


def pytest_sessionfinish(session, exitstatus):
    payload = {
        'database_mode': DATABASE_MODE,
        'total': len(RESULTS),
        'passed': sum(1 for item in RESULTS if item['outcome'] == 'passed'),
        'failed': sum(1 for item in RESULTS if item['outcome'] == 'failed'),
        'results': RESULTS,
    }
    target = ROOT / 'evidence' / 'pytest-results.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
