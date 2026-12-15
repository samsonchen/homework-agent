"""Persistent approval state (state.json) and the append-only event log (events.jsonl)."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path

from .models import ApprovedReason


class AlreadyApproved(Exception):
    pass


class StateStore:
    """Approved reasons with a monotonically increasing version. Callers hold the lock."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._reasons: list[ApprovedReason] = []
        self._version = 0
        self._load()

    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self._reasons = [ApprovedReason(**r) for r in data.get("reasons", [])]
            self._version = int(data.get("version", 0))
        except (OSError, ValueError, TypeError):
            self._reasons, self._version = [], 0

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        payload = {"version": self._version, "reasons": [asdict(r) for r in self._reasons]}
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    @property
    def version(self) -> int:
        return self._version

    def is_approved(self, user_id: str) -> bool:
        return self.approved_for(user_id) is not None

    def approved_for(self, user_id: str) -> ApprovedReason | None:
        return next((r for r in self._reasons if r.user_id == user_id), None)

    def reasons(self) -> list[ApprovedReason]:
        return list(self._reasons)

    def reasons_since(self, version: int) -> list[ApprovedReason]:
        return [r for r in self._reasons if r.version > version]

    def approve(self, reason: ApprovedReason) -> ApprovedReason:
        if self.is_approved(reason.user_id):
            raise AlreadyApproved(reason.user_id)
        stored = replace(reason, version=self._version + 1)
        self._reasons.append(stored)
        self._version = stored.version
        self._save()
        return stored


class EventLog:
    def __init__(self, path: Path):
        self.path = Path(path)

    def append(self, event: dict) -> dict:
        event = {**event, "ts": datetime.now().astimezone().isoformat(timespec="seconds")}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")
        return event

    def read_all(self) -> list[dict]:
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        events = []
        for line in lines:
            try:
                events.append(json.loads(line))
            except ValueError:
                continue
        return events
