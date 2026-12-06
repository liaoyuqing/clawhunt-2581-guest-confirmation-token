from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.database import get_session_factory  # noqa: E402
from app.models import CutVersion, Episode, EpisodeChapter, EpisodeGuest  # noqa: E402
from app.services.confirmations import issue_confirmations_for_episode  # noqa: E402


def main() -> int:
    settings = get_settings()
    session = get_session_factory()()
    try:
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
        session.add(episode)
        session.flush()
        session.add_all(
            [
                EpisodeGuest(
                    org_id=org_id,
                    site_id=site_id,
                    episode_id=episode.id,
                    guest_id=uuid.uuid4(),
                    display_name='林知远',
                    role='guest',
                ),
                EpisodeGuest(
                    org_id=org_id,
                    site_id=site_id,
                    episode_id=episode.id,
                    guest_id=uuid.uuid4(),
                    display_name='许南乔',
                    role='onstage',
                ),
                EpisodeGuest(
                    org_id=org_id,
                    site_id=site_id,
                    episode_id=episode.id,
                    guest_id=uuid.uuid4(),
                    display_name='主持人周衡',
                    role='host',
                ),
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
                CutVersion(
                    org_id=org_id,
                    site_id=site_id,
                    episode_id=episode.id,
                    version_label='v1',
                    duration_ms=1500000,
                    media_key='podcast/episode-12-cut-v1.mp3',
                ),
            ]
        )
        session.commit()

        issued = issue_confirmations_for_episode(session, episode)
        base_url = settings.public_base_url.rstrip('/')
        print(
            json.dumps(
                {
                    'episode_id': str(episode.id),
                    'episode_status': episode.status,
                    'links': [
                        {
                            'guest_id': str(item.confirmation.guest_id),
                            'expires_at': item.confirmation.expires_at.isoformat(),
                            'confirmation_url': base_url
                            + '/api/mini/podcast/confirmations/'
                            + str(item.token),
                        }
                        for item in issued
                    ],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    finally:
        session.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

