import pytest

from homework_agent.models import ApprovedReason
from homework_agent.store import AlreadyApproved, EventLog, StateStore


def make_reason(user_id, detail="食物中毒"):
    return ApprovedReason(
        user_id=user_id, display_name=user_id, submission_id="s-" + user_id,
        category="生病", detail=detail, when="明天", duration="一天",
        scores={"reasonable": 5, "persuasive": 5, "creative": 5}, total=15, version=0,
    )


def test_approve_assigns_versions_and_persists(tmp_path):
    s = StateStore(tmp_path / "state.json")
    r = s.approve(make_reason("u1", detail="流感"))
    assert r.version == 1 and s.version == 1
    assert StateStore(tmp_path / "state.json").is_approved("u1")


def test_reasons_since(tmp_path):
    s = StateStore(tmp_path / "state.json")
    s.approve(make_reason("u1"))
    s.approve(make_reason("u2"))
    assert [r.user_id for r in s.reasons_since(1)] == ["u2"]


def test_double_approve_raises(tmp_path):
    s = StateStore(tmp_path / "state.json")
    s.approve(make_reason("u1"))
    with pytest.raises(AlreadyApproved):
        s.approve(make_reason("u1"))


def test_corrupt_state_starts_fresh(tmp_path):
    (tmp_path / "state.json").write_text("{not json")
    assert StateStore(tmp_path / "state.json").version == 0


def test_event_log_roundtrip_skips_garbage(tmp_path):
    log = EventLog(tmp_path / "events.jsonl")
    log.append({"type": "a"})
    with (tmp_path / "events.jsonl").open("a") as f:
        f.write("garbage\n")
    log.append({"type": "b"})
    assert [e["type"] for e in log.read_all()] == ["a", "b"]


def test_old_state_without_days_loads(tmp_path):
    import json
    (tmp_path / "state.json").write_text(json.dumps({"version": 1, "reasons": [{
        "user_id": "u1", "display_name": "u1", "submission_id": "s", "category": "c", "detail": "d",
        "when": "w", "duration": "x", "scores": {"reasonable": 1, "persuasive": 1, "creative": 1},
        "total": 3, "version": 1}]}))
    s = StateStore(tmp_path / "state.json")
    assert s.version == 1 and s.reasons()[0].days == []
