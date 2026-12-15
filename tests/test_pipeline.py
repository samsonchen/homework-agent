import asyncio

import pytest

from homework_agent.agent import AgentOutcome, AgentStep
from homework_agent.config import load_settings
from homework_agent.line_client import LineError
from homework_agent.models import Submission
from homework_agent.pipeline import Pipeline
from homework_agent.store import EventLog, StateStore
from homework_agent.tools import LeaveTools


class FakeLine:
    def __init__(self):
        self.calls, self.texts = [], []
        self.fail_reply = self.fail_push = False

    async def reply(self, token, text):
        self.calls.append(("reply", token))
        self.texts.append(text)
        if self.fail_reply:
            raise LineError("bad token")

    async def push(self, user_id, text):
        self.calls.append(("push", user_id))
        self.texts.append(text)
        if self.fail_push:
            raise LineError("quota")


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def sub(user_id, source="line"):
    return Submission(f"{user_id}-s", user_id, user_id, "請假", 0.0, "2026-12-16T19:00:00+08:00",
                      None if source == "sim" else f"rt-{user_id}", source)


def rejecting_agent(tools, clock=None, advance=0.0, gate=None, verdict=True):
    async def agent(run_id, s, on_step):
        on_step(AgentStep("tool_call", "reject_leave", "{}"))
        if gate is not None:
            await gate.wait()
        if clock is not None:
            clock.now += advance
        if verdict:
            await tools.reject_leave(run_id, reject_type="not_funny", reason="x", body="不好笑")
        return AgentOutcome(ok=True, timed_out=False, error=None)
    return agent


@pytest.fixture
def env(tmp_path):
    settings = load_settings({"LINE_CHANNEL_SECRET": "s", "LINE_CHANNEL_ACCESS_TOKEN": "t"})
    events = []
    tools = LeaveTools(StateStore(tmp_path / "state.json"), on_event=lambda e: None)
    log = EventLog(tmp_path / "events.jsonl")
    line = FakeLine()
    clock = Clock()

    def make(agent_factory, **overrides):
        s = settings if not overrides else type(settings)(**{**settings.__dict__, **overrides})
        return Pipeline(s, tools, log, line, agent_factory(tools), events.append, clock=clock)
    return make, line, events, clock, log


async def test_reply_within_deadline(env):
    make, line, events, clock, _ = env
    p = make(rejecting_agent)
    p.submit(sub("u1"))
    await p.drain(5)
    assert line.calls == [("reply", "rt-u1")]
    assert line.texts[0].startswith("u1，駁回")


async def test_late_result_is_pushed(env):
    make, line, events, clock, _ = env
    p = make(lambda t: rejecting_agent(t, clock=clock, advance=60))
    p.submit(sub("u1"))
    await p.drain(5)
    assert line.calls == [("push", "u1")]
    assert [e for e in events if e["type"] == "message_sent"][0]["method"] == "push"


async def test_reply_failure_falls_back_to_push_once(env):
    make, line, events, clock, _ = env
    line.fail_reply = True
    p = make(rejecting_agent)
    p.submit(sub("u1"))
    await p.drain(5)
    assert line.calls == [("reply", "rt-u1"), ("push", "u1")]


async def test_push_failure_not_retried(env):
    make, line, events, clock, _ = env
    line.fail_push = True
    p = make(lambda t: rejecting_agent(t, clock=clock, advance=60))
    p.submit(sub("u1"))
    await p.drain(5)
    assert line.calls == [("push", "u1")]
    assert events[-1]["type"] == "message_failed"


async def test_second_message_while_in_flight_is_ignored(env):
    make, line, events, clock, _ = env
    gate = asyncio.Event()
    p = make(lambda t: rejecting_agent(t, gate=gate))
    assert p.submit(sub("u1")) is True
    await asyncio.sleep(0)
    assert p.submit(sub("u1")) is False
    gate.set()
    await p.drain(5)
    assert len(line.calls) == 1
    assert any(e["type"] == "submission_ignored" for e in events)


async def test_no_verdict_sends_fallback(env):
    make, line, events, clock, _ = env
    p = make(lambda t: rejecting_agent(t, verdict=False))
    p.submit(sub("u1"))
    await p.drain(5)
    assert "沒有審到" in line.texts[0]
    assert any(e["type"] == "agent_failed" and e["reason"] == "no_verdict" for e in events)


async def test_agent_exception_sends_fallback(env):
    make, line, events, clock, _ = env

    def boom(tools):
        async def agent(run_id, s, on_step):
            raise RuntimeError("crash")
        return agent
    p = make(boom)
    p.submit(sub("u1"))
    await p.drain(5)
    assert "沒有審到" in line.texts[0]
    assert any(e["type"] == "agent_failed" and e["reason"] == "error" for e in events)


async def test_concurrency_cap_respected(env):
    make, line, events, clock, _ = env
    running, peak = 0, 0

    def counting(tools):
        async def agent(run_id, s, on_step):
            nonlocal running, peak
            running += 1
            peak = max(peak, running)
            await asyncio.sleep(0.01)
            running -= 1
            await tools.reject_leave(run_id, reject_type="not_funny", reason="x", body="y")
            return AgentOutcome(ok=True, timed_out=False, error=None)
        return agent
    p = make(counting, max_concurrency=3)
    for i in range(10):
        p.submit(sub(f"u{i}"))
    await p.drain(10)
    assert peak == 3 and len(line.calls) == 10


async def test_sim_source_never_calls_line(env):
    make, line, events, clock, _ = env
    p = make(rejecting_agent)
    p.submit(sub("sim-小明", source="sim"))
    await p.drain(5)
    assert line.calls == []
    assert [e for e in events if e["type"] == "message_sent"][0]["method"] == "sim"


async def test_event_order_and_log(env):
    make, line, events, clock, log = env
    p = make(rejecting_agent)
    p.submit(sub("u1"))
    await p.drain(5)
    types = [e["type"] for e in events]
    assert types == ["submission_received", "agent_started", "agent_step", "verdict", "message_sent"]
    assert all(e["submission_id"] == "u1-s" for e in events)
    assert [e["type"] for e in log.read_all()] == types


async def test_closing_pipeline_ignores_new_submissions(env):
    make, line, events, clock, _ = env
    p = make(rejecting_agent)
    p.closing = True
    assert p.submit(sub("u1")) is False
    await p.drain(1)
    assert line.calls == [] and events == []


async def test_verdict_event_carries_days(env):
    make, line, events, clock, _ = env

    def approving(tools):
        async def agent(run_id, s, on_step):
            await tools.list_approved_reasons(run_id)
            await tools.approve_leave(run_id, when="週五", duration="一天", category="c", detail="d",
                                      reasonable=5, persuasive=5, creative=5, score_rationale="r",
                                      overall_comment="o", body="b", days=["fri"])
            return AgentOutcome(ok=True, timed_out=False, error=None)
        return agent
    p = make(approving)
    p.submit(sub("u1"))
    await p.drain(5)
    assert [e for e in events if e["type"] == "verdict"][0]["days"] == ["fri"]
