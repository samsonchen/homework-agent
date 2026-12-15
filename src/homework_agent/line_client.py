"""Minimal LINE Messaging API client: signature check, webhook parsing, reply, push, profile."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from collections import OrderedDict
from dataclasses import dataclass
from typing import Literal

import httpx

API = "https://api.line.me/v2/bot"


class LineError(Exception):
    pass


def verify_signature(secret: str, body: bytes, signature: str) -> bool:
    digest = hmac.new(secret.encode(), body, hashlib.sha256).digest()
    return hmac.compare_digest(base64.b64encode(digest).decode(), signature or "")


@dataclass
class LineEvent:
    kind: Literal["text", "non_text", "follow", "other"]
    event_id: str
    user_id: str | None
    reply_token: str | None
    text: str | None


def parse_events(body: bytes) -> list[LineEvent]:
    try:
        raw = json.loads(body).get("events") or []
    except (ValueError, AttributeError):
        return []
    events = []
    for e in raw:
        etype = e.get("type")
        msg = e.get("message") or {}
        if etype == "message":
            kind = "text" if msg.get("type") == "text" else "non_text"
        elif etype == "follow":
            kind = "follow"
        else:
            kind = "other"
        events.append(LineEvent(
            kind=kind,
            event_id=e.get("webhookEventId") or "",
            user_id=(e.get("source") or {}).get("userId"),
            reply_token=e.get("replyToken"),
            text=msg.get("text") if kind == "text" else None,
        ))
    return events


class EventDeduper:
    def __init__(self, maxlen: int = 1000):
        self._seen: OrderedDict[str, None] = OrderedDict()
        self._maxlen = maxlen

    def seen(self, event_id: str) -> bool:
        if event_id in self._seen:
            return True
        self._seen[event_id] = None
        if len(self._seen) > self._maxlen:
            self._seen.popitem(last=False)
        return False


class LineClient:
    def __init__(self, token: str, http: httpx.AsyncClient):
        self._http = http
        self._headers = {"Authorization": f"Bearer {token}"}

    async def _post(self, path: str, payload: dict) -> None:
        try:
            r = await self._http.post(f"{API}{path}", json=payload, headers=self._headers, timeout=10)
        except httpx.HTTPError as e:
            raise LineError(str(e)) from e
        if r.status_code >= 300:
            raise LineError(f"{r.status_code}: {r.text[:300]}")

    async def reply(self, reply_token: str, text: str) -> None:
        await self._post("/message/reply", {"replyToken": reply_token, "messages": [{"type": "text", "text": text}]})

    async def push(self, user_id: str, text: str) -> None:
        await self._post("/message/push", {"to": user_id, "messages": [{"type": "text", "text": text}]})

    async def display_name(self, user_id: str) -> str:
        try:
            r = await self._http.get(f"{API}/profile/{user_id}", headers=self._headers, timeout=5)
            if r.status_code == 200:
                return r.json().get("displayName") or "同學"
        except (httpx.HTTPError, ValueError):
            pass
        return "同學"
