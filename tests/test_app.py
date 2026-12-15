import asyncio
import base64
import hashlib
import hmac
import json

import httpx
import pytest

from homework_agent.app import create_app
from homework_agent.config import load_settings
from homework_agent.dashboard import Broadcaster
from homework_agent.messages import NON_TEXT_TEXT
from homework_agent.store import EventLog, StateStore
from homework_agent.tools import LeaveTools, build_mcp

SECRET = "sec"
TEXT_EVENT = {"events": [{"type": "message", "webhookEventId": "e1", "replyToken": "rt",
                          "source": {"userId": "u1"}, "message": {"type": "text", "text": "請假"}}]}
STICKER_EVENT = {"events": [{"type": "message", "webhookEventId": "e2", "replyToken": "rt2",
                             "source": {"userId": "u1"}, "message": {"type": "sticker"}}]}
FOLLOW_EVENT = {"events": [{"type": "follow", "webhookEventId": "e3", "replyToken": "rt3",
                            "source": {"userId": "u1"}}]}


class FakePipeline:
    def __init__(self):
        self.subs = []

    def submit(self, sub):
        self.subs.append(sub)
        return True


class FakeLine:
    def __init__(self):
        self.texts = []

    async def reply(self, token, text):
        self.texts.append(text)

    async def push(self, user_id, text):
        self.texts.append(text)

    async def display_name(self, user_id):
        return "小明"


async def settle():
    await asyncio.sleep(0.05)


def signed(payload):
    body = json.dumps(payload).encode()
    sig = base64.b64encode(hmac.new(SECRET.encode(), body, hashlib.sha256).digest()).decode()
    return {"content": body, "headers": {"X-Line-Signature": sig}}


def build(tmp_path, simulator=True, qr=None):
    settings = load_settings({"LINE_CHANNEL_SECRET": SECRET, "LINE_CHANNEL_ACCESS_TOKEN": "t",
                              "OA_ID": "@289imqry", "OA_QR_IMAGE": str(qr) if qr else ""})
    pipeline, line = FakePipeline(), FakeLine()
    log = EventLog(tmp_path / "events.jsonl")
    tools = LeaveTools(StateStore(tmp_path / "state.json"), on_event=lambda e: None)
    app = create_app(settings=settings, pipeline=pipeline, line=line, log=log,
                     broadcaster=Broadcaster(), mcp=build_mcp(tools), simulator=simulator)
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    return client, pipeline, line, log


async def test_webhook_rejects_bad_signature(tmp_path):
    client, *_ = build(tmp_path)
    r = await client.post("/webhook", content=b"{}", headers={"X-Line-Signature": "bad"})
    assert r.status_code == 400


async def test_webhook_text_submits(tmp_path):
    client, pipeline, line, _ = build(tmp_path)
    r = await client.post("/webhook", **signed(TEXT_EVENT))
    assert r.status_code == 200
    await settle()
    s = pipeline.subs[0]
    assert (s.text, s.source, s.display_name, s.reply_token, s.user_id) == ("請假", "line", "小明", "rt", "u1")


async def test_webhook_redelivery_deduped(tmp_path):
    client, pipeline, *_ = build(tmp_path)
    await client.post("/webhook", **signed(TEXT_EVENT))
    await client.post("/webhook", **signed(TEXT_EVENT))
    await settle()
    assert len(pipeline.subs) == 1


async def test_non_text_gets_fixed_reply(tmp_path):
    client, pipeline, line, _ = build(tmp_path)
    await client.post("/webhook", **signed(STICKER_EVENT))
    await settle()
    assert line.texts == [NON_TEXT_TEXT] and pipeline.subs == []


async def test_follow_gets_nothing(tmp_path):
    client, pipeline, line, _ = build(tmp_path)
    await client.post("/webhook", **signed(FOLLOW_EVENT))
    await settle()
    assert line.texts == [] and pipeline.subs == []


async def test_simulate_only_when_enabled(tmp_path):
    client, *_ = build(tmp_path, simulator=False)
    r = await client.post("/api/simulate", json={"display_name": "a", "text": "b"})
    assert r.status_code in (404, 405)


async def test_simulate_submits_sim(tmp_path):
    client, pipeline, *_ = build(tmp_path)
    r = await client.post("/api/simulate", json={"display_name": "阿華", "text": "請假"})
    assert r.status_code == 200
    s = pipeline.subs[0]
    assert (s.source, s.user_id, s.reply_token) == ("sim", "sim-阿華", None)


async def test_config_endpoint(tmp_path):
    client, *_ = build(tmp_path)
    assert (await client.get("/api/config")).json() == {"oa_id": "@289imqry", "has_qr": False, "simulator": True}


async def test_qr_served(tmp_path):
    qr = tmp_path / "qr.png"
    qr.write_bytes(b"\x89PNG")
    client, *_ = build(tmp_path, qr=qr)
    r = await client.get("/qr")
    assert r.status_code == 200 and r.content == b"\x89PNG"


async def test_index_served(tmp_path):
    client, *_ = build(tmp_path)
    r = await client.get("/")
    assert r.status_code == 200 and "人資長" in r.text


async def test_broadcaster_fanout():
    b = Broadcaster()
    with b.listen() as q:
        b.publish({"type": "x"})
        assert await asyncio.wait_for(q.get(), 1) == {"type": "x"}
    b.publish({"type": "y"})
    assert q.empty()


async def test_broadcaster_close_wakes_listeners():
    b = Broadcaster()
    with b.listen() as q:
        b.close()
        assert await asyncio.wait_for(q.get(), 1) is None
    assert b.closed
