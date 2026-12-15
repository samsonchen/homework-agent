import base64
import hashlib
import hmac
import json

import httpx
import pytest

from homework_agent.line_client import EventDeduper, LineClient, LineError, parse_events, verify_signature


def test_signature_roundtrip():
    body = b'{"events":[]}'
    sig = base64.b64encode(hmac.new(b"sec", body, hashlib.sha256).digest()).decode()
    assert verify_signature("sec", body, sig) and not verify_signature("sec", body, "bad")


def test_parse_kinds():
    evs = parse_events(json.dumps({"events": [
        {"type": "message", "webhookEventId": "1", "replyToken": "rt", "source": {"userId": "u"},
         "message": {"type": "text", "text": "請假"}},
        {"type": "message", "webhookEventId": "2", "replyToken": "rt2", "source": {"userId": "u"},
         "message": {"type": "sticker"}},
        {"type": "follow", "webhookEventId": "3", "source": {"userId": "u"}},
        {"type": "unfollow", "webhookEventId": "4", "source": {"userId": "u"}},
    ]}).encode())
    assert [e.kind for e in evs] == ["text", "non_text", "follow", "other"]
    assert evs[0].text == "請假" and evs[0].reply_token == "rt" and evs[0].user_id == "u"


def test_parse_bad_body():
    assert parse_events(b"not json") == []


def test_dedupe_event_ids():
    d = EventDeduper()
    assert not d.seen("a") and d.seen("a")


async def test_reply_error_raises():
    transport = httpx.MockTransport(lambda req: httpx.Response(400, json={"message": "Invalid reply token"}))
    client = LineClient("t", httpx.AsyncClient(transport=transport))
    with pytest.raises(LineError):
        await client.reply("rt", "hi")


async def test_push_sends_text():
    seen = {}

    def handler(req):
        seen["url"] = str(req.url)
        seen["auth"] = req.headers["authorization"]
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json={})

    await LineClient("tok", httpx.AsyncClient(transport=httpx.MockTransport(handler))).push("u1", "嗨")
    assert seen["url"] == "https://api.line.me/v2/bot/message/push"
    assert seen["auth"] == "Bearer tok"
    assert seen["body"] == {"to": "u1", "messages": [{"type": "text", "text": "嗨"}]}


async def test_display_name_fallback():
    transport = httpx.MockTransport(lambda req: httpx.Response(404))
    assert await LineClient("t", httpx.AsyncClient(transport=transport)).display_name("u") == "同學"


async def test_display_name_ok():
    transport = httpx.MockTransport(lambda req: httpx.Response(200, json={"displayName": "小明"}))
    assert await LineClient("t", httpx.AsyncClient(transport=transport)).display_name("u") == "小明"
