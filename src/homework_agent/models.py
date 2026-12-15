"""Core data records shared across modules."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


@dataclass
class Submission:
    id: str
    user_id: str
    display_name: str
    text: str
    received_at: float  # time.monotonic() at receipt
    received_wall: str  # ISO 8601 local time
    reply_token: str | None
    source: Literal["line", "sim"]


@dataclass
class ApprovedReason:
    user_id: str
    display_name: str
    submission_id: str
    category: str
    detail: str
    when: str
    duration: str
    scores: dict[str, int]
    total: int
    version: int
    days: list[str] = field(default_factory=list)  # weekdays on the demo calendar: mon..sun


@dataclass
class Verdict:
    approved: bool
    body: str
    reject_type: str | None = None
    reject_reason: str | None = None
    reason: ApprovedReason | None = None
    score_rationale: str | None = None
    overall_comment: str | None = None
