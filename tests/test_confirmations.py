from __future__ import annotations

import hashlib
import uuid
from datetime import timedelta
from urllib.parse import parse_qs, urlencode, urlparse

import pytest
from sqlalchemy import MetaData, Table, Text as SAText, cast, func, inspect, select

from app.config import get_settings
from app.models import CutVersion, Episode, EpisodeFlowLog, GuestConfirmation, StaffReminder
from app.security import PREVIEW_KEY_VERSION, sign_preview, utcnow
from app.services import confirmations as service

ALL_CONFIRMED = {'summary': 'confirmed', 'chapters': 'confirmed', 'cut_version': 'confirmed'}


def confirmation_path(token: str) -> str:
    return '/api/mini/podcast/confirmations/' + token


def submit(client, token: str, item_results: dict | None = None, comment: str | None = None):
    body: dict = {}
    if item_results is not None:
        body['item_results'] = item_results
    if comment is not None:
        body['comment'] = comment
    return client.post(confirmation_path(token), json=body)


def episode_status(db, episode_id):
    db.expire_all()
    return db.scalar(select(Episode.status).where(Episode.id == episode_id))


def confirmation_row(db, confirmation_id):
    db.expire_all()
    return db.get(GuestConfirmation, confirmation_id)


def logs_for(db, episode_id, trigger):
    db.expire_all()
    return db.scalars(
        select(EpisodeFlowLog)
        .where(
            EpisodeFlowLog.episode_id == episode_id,
            EpisodeFlowLog.trigger == trigger,
        )
        .order_by(EpisodeFlowLog.created_at, EpisodeFlowLog.id)
    ).all()


def test_ac1_two_guests_confirm_episode_ready(client, db, round_data, ac_record):
    first_guest, second_guest = round_data.guests[0], round_data.guests[1]
    first = submit(client, first_guest['token'], ALL_CONFIRMED)
    assert first.status_code == 200
    assert first.json()['episode_status'] == 'guest_confirming'
    assert first.json()['all_guests_confirmed'] is False

    second = submit(client, second_guest['token'], ALL_CONFIRMED)
    assert second.status_code == 200
    body = second.json()
    assert body['decision'] == 'confirm'
    assert body['all_guests_confirmed'] is True
    status = episode_status(db, round_data.episode_id)
    assert status == 'ready'
    confirmed_logs = logs_for(db, round_data.episode_id, 'guest_confirmed')
    assert len(confirmed_logs) == 1
    ac_record(
        'AC1',
        'episode status after two guest confirmations',
        'ready',
        status,
        'guest_confirmed flow log count=' + str(len(confirmed_logs)),
    )


def test_ac2_changes_requested_returns_episode_to_draft(client, db, round_data, ac_record):
    comment = '第 2 章开头请缩短 20 秒，剪辑版本改用 v2 的开场白'
    response = submit(
        client,
        round_data.guests[0]['token'],
        {'summary': 'confirmed', 'chapters': 'changes_requested', 'cut_version': 'confirmed'},
        comment,
    )
    assert response.status_code == 200
    body = response.json()
    assert body['status'] == 'changes_requested'
    assert body['decision'] == 'changes_requested'
    assert body['episode_status'] == 'draft'
    assert body['all_guests_confirmed'] is False

    status = episode_status(db, round_data.episode_id)
    assert status == 'draft'
    change_logs = logs_for(db, round_data.episode_id, 'guest_requested_changes')
    assert len(change_logs) == 1
    log = change_logs[0]
    assert log.from_status == 'guest_confirming'
    assert log.to_status == 'draft'
    assert log.comment == comment
    ac_record(
        'AC2',
        'episode status after one guest requests changes',
        'draft',
        status,
        'flow log comment=' + str(log.comment),
    )


def test_ac3a_database_has_no_plaintext_token(db, round_data, ac_record):
    tokens = [guest['token'] for guest in round_data.guests if guest['token']]
    assert len(tokens) == 2
    # Portable scan: SQLAlchemy inspection + CAST works on PostgreSQL and SQLite.
    bind = db.get_bind()
    inspector = inspect(bind)
    hits = []
    for table_name in inspector.get_table_names():
        table = Table(table_name, MetaData(), autoload_with=bind)
        for token in tokens:
            for column in table.columns:
                count = db.scalar(
                    select(func.count())
                    .select_from(table)
                    .where(cast(column, SAText).like('%' + token + '%'))
                )
                if count:
                    hits.append((table_name, column.name))
    assert hits == []

    token = tokens[0]
    row = confirmation_row(db, round_data.guests[0]['confirmation_id'])
    digest = row.token_hash
    assert row.status == 'pending'
    assert digest == hashlib.sha256(token.encode('utf-8')).hexdigest()
    assert digest != token
    assert len(digest) == 64
    ac_record(
        'AC3',
        'plaintext token occurrences across text, uuid and jsonb columns',
        '0',
        len(hits),
        'token_hash equals sha256(token) and has 64 hex characters',
    )


def test_ac3b_expired_token_returns_410(client, db, round_data, ac_record):
    row = confirmation_row(db, round_data.guests[0]['confirmation_id'])
    row.expires_at = utcnow() - timedelta(seconds=1)
    db.commit()
    response = client.get(confirmation_path(round_data.guests[0]['token']))
    assert response.status_code == 410
    assert response.json()['detail']['code'] == 'confirmation_expired'
    row = confirmation_row(db, round_data.guests[0]['confirmation_id'])
    assert row.status == 'expired'
    ac_record(
        'AC3',
        'expired confirmation token GET status',
        '410',
        response.status_code,
        'database status after expired access=' + row.status,
    )


def test_submit_after_expiry_returns_410(client, db, round_data):
    token = round_data.guests[0]['token']
    row = confirmation_row(db, round_data.guests[0]['confirmation_id'])
    row.expires_at = utcnow() - timedelta(seconds=1)
    db.commit()

    response = submit(client, token, ALL_CONFIRMED)
    assert response.status_code == 410
    assert response.json()['detail']['code'] == 'confirmation_expired'

    row = confirmation_row(db, round_data.guests[0]['confirmation_id'])
    assert row.status == 'expired'
    assert row.responded_at is None
    assert episode_status(db, round_data.episode_id) == 'guest_confirming'
    assert logs_for(db, round_data.episode_id, 'guest_confirmed') == []


def test_confirmation_detail_contains_summary_chapters_and_signed_preview(client, round_data):
    response = client.get(confirmation_path(round_data.guests[0]['token']))
    assert response.status_code == 200
    body = response.json()
    assert body['status'] == 'pending'
    assert body['episode']['summary'].startswith('与两位嘉宾聊产业园区')
    assert body['episode']['status'] == 'guest_confirming'
    assert [chapter['seq'] for chapter in body['chapters']] == [1, 2]
    assert [item['key'] for item in body['items']] == ['summary', 'chapters', 'cut_version']
    assert body['cut']['version_label'] == 'v1'
    preview_url = body['cut']['preview_url']
    parsed = urlparse(preview_url)
    assert parsed.path.endswith('/preview')
    query = parse_qs(parsed.query)
    assert query['org'][0] == str(round_data.org_id)
    assert query['ver'][0] == PREVIEW_KEY_VERSION
    assert 'exp' in query
    assert 'sig' in query
    preview = client.get(parsed.path + '?' + parsed.query)
    assert preview.status_code == 200
    assert preview.json()['version_label'] == 'v1'


def test_preview_signature_rejects_tampering(client, round_data):
    body = client.get(confirmation_path(round_data.guests[0]['token'])).json()
    parsed = urlparse(body['cut']['preview_url'])
    query = parse_qs(parsed.query)
    query['sig'] = ['deadbeef']
    tampered = parsed.path + '?' + urlencode({key: value[0] for key, value in query.items()})
    response = client.get(tampered)
    assert response.status_code == 403
    assert response.json()['detail']['code'] == 'invalid_signature'


def test_preview_cross_tenant_token_is_rejected(client, db, round_data):
    other_org_id = uuid.uuid4()
    other_site_id = uuid.uuid4()
    other_episode = Episode(
        org_id=other_org_id,
        site_id=other_site_id,
        title='另一租户的节目',
        summary='不应被跨租户预览令牌读取。',
        status='draft',
    )
    db.add(other_episode)
    db.flush()
    other_cut = CutVersion(
        org_id=other_org_id,
        site_id=other_site_id,
        episode_id=other_episode.id,
        version_label='v1',
        duration_ms=900000,
        media_key='other-org/episode-cut-v1.mp3',
    )
    db.add(other_cut)
    db.commit()

    expires_at = int(utcnow().timestamp()) + 600
    # A signature minted for org A over org B's cut is structurally valid but
    # must be rejected once the target resource's tenant is checked.
    signature = sign_preview(
        get_settings().media_signing_secret,
        str(round_data.org_id),
        str(other_cut.id),
        expires_at,
    )
    url = (
        '/media/cuts/'
        + str(other_cut.id)
        + '/preview?org='
        + str(round_data.org_id)
        + '&ver='
        + PREVIEW_KEY_VERSION
        + '&exp='
        + str(expires_at)
        + '&sig='
        + signature
    )
    response = client.get(url)
    assert response.status_code == 403
    assert response.json()['detail']['code'] == 'cross_tenant_preview'


def test_second_submission_returns_409(client, round_data):
    token = round_data.guests[0]['token']
    first = submit(client, token, ALL_CONFIRMED)
    assert first.status_code == 200
    second = submit(client, token, ALL_CONFIRMED)
    assert second.status_code == 409
    assert second.json()['detail']['code'] == 'already_responded'
    receipt = client.get(confirmation_path(token))
    assert receipt.status_code == 200
    assert receipt.json()['status'] == 'confirmed'


def test_unknown_token_returns_404(client):
    response = client.get('/api/mini/podcast/confirmations/not-a-real-token-value-000000')
    assert response.status_code == 404
    assert response.json()['detail']['code'] == 'confirmation_not_found'


def test_changes_without_comment_returns_422(client, round_data):
    response = submit(
        client,
        round_data.guests[0]['token'],
        {'summary': 'changes_requested', 'chapters': 'confirmed', 'cut_version': 'confirmed'},
    )
    assert response.status_code == 422
    assert response.json()['detail']['code'] == 'invalid_submission'


def test_unsupported_item_value_is_rejected(client, round_data):
    response = submit(
        client,
        round_data.guests[0]['token'],
        {'summary': 'maybe', 'chapters': 'confirmed', 'cut_version': 'confirmed'},
    )
    assert response.status_code == 422


def test_host_is_not_issued_a_confirmation(db, round_data):
    rows = db.scalars(
        select(GuestConfirmation).where(GuestConfirmation.episode_id == round_data.episode_id)
    ).all()
    assert len(rows) == 2
    issued_guest_ids = {row.guest_id for row in rows}
    assert round_data.host['guest_id'] not in issued_guest_ids
    assert {guest['guest_id'] for guest in round_data.guests[:2]} == issued_guest_ids


def test_other_guest_is_blocked_after_changes_requested(client, db, round_data):
    changed = submit(
        client,
        round_data.guests[0]['token'],
        {'summary': 'changes_requested', 'chapters': 'confirmed', 'cut_version': 'confirmed'},
        '节目介绍里请补一句本期嘉宾所在园区',
    )
    assert changed.status_code == 200
    assert episode_status(db, round_data.episode_id) == 'draft'
    blocked = submit(client, round_data.guests[1]['token'], ALL_CONFIRMED)
    assert blocked.status_code == 409
    assert blocked.json()['detail']['code'] == 'episode_not_confirming'
    readable = client.get(confirmation_path(round_data.guests[1]['token']))
    assert readable.status_code == 409


def test_issue_is_rejected_when_episode_is_ready(db, round_data):
    episode = db.get(Episode, round_data.episode_id)
    episode.status = 'ready'
    db.commit()
    with pytest.raises(service.IssueRejected):
        service.issue_confirmations_for_episode(db, episode)


def test_reissue_requires_admin_token(client, db, round_data):
    row = confirmation_row(db, round_data.guests[0]['confirmation_id'])
    row.status = 'expired'
    db.commit()
    response = client.post(
        '/api/admin/podcast/episodes/' + str(round_data.episode_id) + '/confirmations/reissue',
        json={},
    )
    assert response.status_code == 401
    assert response.json()['detail']['code'] == 'unauthorized'


def test_reissue_rotates_expired_token(client, db, round_data):
    row = confirmation_row(db, round_data.guests[0]['confirmation_id'])
    row.expires_at = utcnow() - timedelta(seconds=1)
    db.commit()
    expired = service.expire_overdue(db)
    assert len(expired) == 1
    old_token = round_data.guests[0]['token']
    assert client.get(confirmation_path(old_token)).status_code == 410

    response = client.post(
        '/api/admin/podcast/episodes/' + str(round_data.episode_id) + '/confirmations/reissue',
        json={},
        headers={'X-Admin-Token': 'test-admin-token'},
    )
    assert response.status_code == 200
    body = response.json()
    assert body['reissued_count'] == 1
    new_url = body['confirmations'][0]['confirmation_url']
    parsed = urlparse(new_url)
    new_token = parsed.path.rsplit('/', 1)[-1]
    assert new_token != old_token
    assert client.get(parsed.path).status_code == 200
    assert client.get(confirmation_path(old_token)).status_code == 404

    row = confirmation_row(db, round_data.guests[0]['confirmation_id'])
    assert row.status == 'pending'
    assert row.reissue_count == 1
    assert row.token_hash == hashlib.sha256(new_token.encode('utf-8')).hexdigest()
    reminders = db.scalars(
        select(StaffReminder).where(StaffReminder.confirmation_id == row.id)
    ).all()
    assert reminders and all(reminder.status == 'done' for reminder in reminders)
    assert episode_status(db, round_data.episode_id) == 'guest_confirming'
    assert len(logs_for(db, round_data.episode_id, 'confirmation_reissued')) == 1


def test_reissue_without_expired_confirmations_returns_409(client, round_data):
    response = client.post(
        '/api/admin/podcast/episodes/' + str(round_data.episode_id) + '/confirmations/reissue',
        json={},
        headers={'X-Admin-Token': 'test-admin-token'},
    )
    assert response.status_code == 409
    assert response.json()['detail']['code'] == 'reissue_rejected'


def test_expiry_job_marks_expired_and_reminds_staff(client, db, round_data):
    db.expire_all()
    rows = db.scalars(
        select(GuestConfirmation).where(GuestConfirmation.episode_id == round_data.episode_id)
    ).all()
    for row in rows:
        row.expires_at = utcnow() - timedelta(minutes=5)
    db.commit()
    expired = service.expire_overdue(db)
    assert len(expired) == 2
    statuses = db.scalars(
        select(GuestConfirmation.status).where(GuestConfirmation.episode_id == round_data.episode_id)
    ).all()
    assert set(statuses) == {'expired'}
    assert episode_status(db, round_data.episode_id) == 'guest_confirming'
    open_reminders = db.scalars(
        select(StaffReminder).where(
            StaffReminder.episode_id == round_data.episode_id,
            StaffReminder.status == 'open',
        )
    ).all()
    assert len(open_reminders) == 2
    assert all('重新发起确认' in reminder.message for reminder in open_reminders)
    assert len(logs_for(db, round_data.episode_id, 'confirmation_expired')) == 2
    assert client.get(confirmation_path(round_data.guests[0]['token'])).status_code == 410


def test_admin_list_reports_pending_confirmations(client, round_data):
    response = client.get(
        '/api/admin/podcast/episodes/' + str(round_data.episode_id) + '/confirmations',
        headers={'X-Admin-Token': 'test-admin-token'},
    )
    assert response.status_code == 200
    body = response.json()
    assert body['status'] == 'guest_confirming'
    assert len(body['confirmations']) == 2
    assert {item['status'] for item in body['confirmations']} == {'pending'}
