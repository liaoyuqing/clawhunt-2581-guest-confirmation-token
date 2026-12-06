from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from .models import Episode, EpisodeFlowLog


@dataclass(frozen=True)
class Transition:
    trigger: str
    from_status: str
    to_status: str


TRANSITIONS = (
    Transition('send_guest_confirm', 'draft', 'guest_confirming'),
    Transition('guest_confirmed', 'guest_confirming', 'ready'),
    Transition('guest_requested_changes', 'guest_confirming', 'draft'),
    Transition('confirmation_reissued', 'guest_confirming', 'guest_confirming'),
    Transition('confirmation_expired', 'guest_confirming', 'guest_confirming'),
)

BY_TRIGGER = {item.trigger: item for item in TRANSITIONS}


class IllegalTransition(RuntimeError):
    def __init__(self, trigger: str, from_status: str, required: str) -> None:
        super().__init__(
            'trigger ' + trigger + ' requires episode status ' + required + ', current status is ' + from_status
        )
        self.trigger = trigger
        self.from_status = from_status
        self.required = required


def fire(
    db: Session,
    episode: Episode,
    trigger: str,
    *,
    actor_type: str = 'system',
    actor_id=None,
    comment: str | None = None,
    payload: dict | None = None,
) -> EpisodeFlowLog:
    transition = BY_TRIGGER.get(trigger)
    if transition is None:
        raise IllegalTransition(trigger, episode.status, 'a registered trigger')
    if episode.status != transition.from_status:
        raise IllegalTransition(trigger, episode.status, transition.from_status)
    episode.status = transition.to_status
    log = EpisodeFlowLog(
        org_id=episode.org_id,
        site_id=episode.site_id,
        episode_id=episode.id,
        from_status=transition.from_status,
        to_status=transition.to_status,
        trigger=trigger,
        comment=comment,
        actor_type=actor_type,
        actor_id=actor_id,
        payload=payload,
    )
    db.add(log)
    db.flush()
    return log

