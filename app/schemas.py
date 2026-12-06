from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

ItemStatus = Literal['confirmed', 'changes_requested']


class ItemResults(BaseModel):
    summary: ItemStatus = 'confirmed'
    chapters: ItemStatus = 'confirmed'
    cut_version: ItemStatus = 'confirmed'


class SubmitRequest(BaseModel):
    item_results: ItemResults = Field(default_factory=ItemResults)
    comment: str | None = Field(default=None, max_length=2000)


class ReissueRequest(BaseModel):
    guest_ids: list[uuid.UUID] | None = None


class ItemOut(BaseModel):
    key: str
    label: str
    status: str


class GuestOut(BaseModel):
    guest_id: uuid.UUID
    display_name: str
    role: str


class EpisodeOut(BaseModel):
    episode_id: uuid.UUID
    title: str
    summary: str
    status: str


class ChapterOut(BaseModel):
    seq: int
    title: str
    summary: str
    start_ms: int
    end_ms: int


class CutOut(BaseModel):
    cut_version_id: uuid.UUID
    version_label: str
    duration_ms: int
    preview_url: str | None
    preview_expires_at: datetime | None


class ConfirmationOut(BaseModel):
    confirmation_id: uuid.UUID
    status: str
    expires_at: datetime
    responded_at: datetime | None
    comment: str | None
    items: list[ItemOut]
    guest: GuestOut
    episode: EpisodeOut
    chapters: list[ChapterOut]
    cut: CutOut | None


class SubmitOut(BaseModel):
    confirmation_id: uuid.UUID
    status: str
    decision: str
    episode_status: str
    responded_at: datetime | None
    all_guests_confirmed: bool


class ReissuedOut(BaseModel):
    confirmation_id: uuid.UUID
    guest_id: uuid.UUID
    display_name: str
    expires_at: datetime
    confirmation_url: str


class ReissueOut(BaseModel):
    episode_id: uuid.UUID
    reissued_count: int
    confirmations: list[ReissuedOut]


class AdminConfirmationOut(BaseModel):
    confirmation_id: uuid.UUID
    guest_id: uuid.UUID
    display_name: str
    role: str
    status: str
    expires_at: datetime
    responded_at: datetime | None
    reissue_count: int


class AdminConfirmationList(BaseModel):
    episode_id: uuid.UUID
    status: str
    confirmations: list[AdminConfirmationOut]

