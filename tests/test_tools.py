import pytest

from homework_agent.models import Submission
from homework_agent.store import StateStore
from homework_agent.tools import LeaveTools

SCORES = {"reasonable": 7, "persuasive": 6, "creative": 8}
APPROVE = dict(
    when="明天", duration="一天", category="生病", detail="流感",
    score_rationale="r", overall_comment="o", body="准", days=["mon"], **SCORES,
)


@pytest.fixture
def tools(tmp_path):
    return LeaveTools(StateStore(tmp_path / "state.json"), on_event=lambda e: None)


@pytest.fixture
def sub():
    def make(user_id):
        return Submission(user_id + "-s", user_id, user_id, "請假", 0.0, "2026-12-16T19:00:00", "rt", "line")
    return make


async def test_approve_ok(tools, sub):
    tools.register("r1", sub("u1"))
    await tools.list_approved_reasons("r1")
    assert (await tools.approve_leave("r1", **APPROVE))["status"] == "ok"
    v = tools.pop_verdict("r1")
    assert v.approved and v.reason.total == sum(SCORES.values())


async def test_conflict_then_recheck(tools, sub):
    tools.register("a", sub("u1"))
    tools.register("b", sub("u2"))
    await tools.list_approved_reasons("a")
    await tools.list_approved_reasons("b")
    await tools.approve_leave("a", **APPROVE)
    r = await tools.approve_leave("b", **APPROVE)
    assert r["status"] == "conflict" and len(r["new_reasons"]) == 1
    r2 = await tools.approve_leave("b", **APPROVE, rechecked_against=r["checked_up_to"])
    assert r2["status"] == "ok"


async def commit_other(tools, sub, n):
    tools.register(f"o{n}", sub(f"u{n}"))
    await tools.list_approved_reasons(f"o{n}")
    assert (await tools.approve_leave(f"o{n}", **APPROVE))["status"] == "ok"


async def test_recheck_commits_even_if_more_arrived(tools, sub):
    tools.register("b", sub("u0"))
    await tools.list_approved_reasons("b")
    await commit_other(tools, sub, 1)
    r = await tools.approve_leave("b", **APPROVE)
    assert r["status"] == "conflict"
    await commit_other(tools, sub, 2)  # arrives while b is rechecking
    assert (await tools.approve_leave("b", **APPROVE, rechecked_against=r["checked_up_to"]))["status"] == "ok"


async def test_retry_without_recheck_conflicts_again(tools, sub):
    tools.register("b", sub("u0"))
    await tools.list_approved_reasons("b")
    await commit_other(tools, sub, 1)
    assert (await tools.approve_leave("b", **APPROVE))["status"] == "conflict"
    assert (await tools.approve_leave("b", **APPROVE))["status"] == "conflict"


async def test_made_up_rechecked_against_is_ignored(tools, sub):
    tools.register("b", sub("u0"))
    await tools.list_approved_reasons("b")
    await commit_other(tools, sub, 1)
    assert (await tools.approve_leave("b", **APPROVE, rechecked_against=9999))["status"] == "conflict"


async def test_agent_that_never_rechecks_is_rejected_at_cap(tools, sub):
    tools.register("b", sub("u0"))
    await tools.list_approved_reasons("b")
    await commit_other(tools, sub, 1)
    statuses = [(await tools.approve_leave("b", **APPROVE))["status"] for _ in range(6)]
    assert statuses == ["conflict"] * 5 + ["rejected_by_system"]
    assert tools.pop_verdict("b").reject_type == "duplicate"


async def test_already_approved_user(tools, sub):
    tools.register("a", sub("u1"))
    await tools.approve_leave("a", **APPROVE)
    tools.register("b", sub("u1"))
    assert (await tools.approve_leave("b", **APPROVE))["status"] == "already_approved"


async def test_second_decision_rejected(tools, sub):
    tools.register("a", sub("u1"))
    await tools.reject_leave("a", reject_type="not_funny", reason="x", body="y")
    assert (await tools.approve_leave("a", **APPROVE))["status"] == "error"


async def test_bad_score_is_error(tools, sub):
    tools.register("a", sub("u1"))
    assert (await tools.approve_leave("a", **{**APPROVE, "creative": 11}))["status"] == "error"
    assert tools.pop_verdict("a") is None


async def test_bad_reject_type_is_error(tools, sub):
    tools.register("a", sub("u1"))
    assert (await tools.reject_leave("a", reject_type="nope", reason="x", body="y"))["status"] == "error"


async def test_user_status_and_attempts(tools, sub):
    tools.register("a", sub("u1"))
    await tools.reject_leave("a", reject_type="not_funny", reason="x", body="y")
    tools.pop_verdict("a")
    tools.register("b", sub("u1"))
    st = await tools.get_user_status("b")
    assert st == {"display_name": "u1", "approved": False, "approved_reason": None, "previous_attempts": 1}


async def test_unknown_run_is_error(tools):
    assert (await tools.get_user_status("zzz"))["status"] == "error"


async def test_build_mcp_lists_four_tools(tools):
    from homework_agent.tools import build_mcp
    names = {t.name for t in await build_mcp(tools).list_tools()}
    assert names == {"get_user_status", "list_approved_reasons", "approve_leave", "reject_leave"}


async def test_approve_records_days(tools, sub):
    tools.register("a", sub("u1"))
    await tools.list_approved_reasons("a")
    assert (await tools.approve_leave("a", **{**APPROVE, "days": ["wed", "thu"]}))["status"] == "ok"
    assert tools.pop_verdict("a").reason.days == ["wed", "thu"]
    assert tools.store.reasons()[0].days == ["wed", "thu"]


async def test_approve_rejects_bad_days(tools, sub):
    tools.register("a", sub("u1"))
    await tools.list_approved_reasons("a")
    assert (await tools.approve_leave("a", **{**APPROVE, "days": []}))["status"] == "error"
    assert (await tools.approve_leave("a", **{**APPROVE, "days": ["funday"]}))["status"] == "error"
    assert tools.pop_verdict("a") is None


async def test_days_deduplicated_in_week_order(tools, sub):
    tools.register("a", sub("u1"))
    await tools.list_approved_reasons("a")
    await tools.approve_leave("a", **{**APPROVE, "days": ["sun", "mon", "sun"]})
    assert tools.pop_verdict("a").reason.days == ["mon", "sun"]
