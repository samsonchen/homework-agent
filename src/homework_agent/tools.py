"""Leave-judging tools exposed to the claude -p agent over MCP.

Each agent run is identified by the X-Run-Id header, so a run can only act on its own submission.
"""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

from mcp.server.mcpserver import Context, MCPServer

from .models import ApprovedReason, Submission, Verdict
from .store import StateStore

REJECT_TYPES = ("missing_info", "too_vague", "not_logical", "not_funny", "duplicate", "already_approved")
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
MAX_APPROVE_CALLS = 6  # safety net for an agent that keeps retrying without rechecking
SYSTEM_DUPLICATE_BODY = "同時間太多人送出相近的理由，這次先駁回，請換個理由再送一次。"


@dataclass
class _Run:
    sub: Submission
    seen_version: int | None = None
    approve_calls: int = 0
    conflict_version: int | None = None  # checked_up_to of the last conflict returned to this run
    verdict: Verdict | None = None


def _error(message: str) -> dict:
    return {"status": "error", "message": message}


class LeaveTools:
    def __init__(self, store: StateStore, on_event: Callable[[dict], None]):
        self.store = store
        self.on_event = on_event
        self._runs: dict[str, _Run] = {}
        self._attempts: Counter[str] = Counter()
        self._lock = asyncio.Lock()

    def register(self, run_id: str, sub: Submission) -> None:
        self._runs[run_id] = _Run(sub)

    def pop_verdict(self, run_id: str) -> Verdict | None:
        run = self._runs.pop(run_id, None)
        if run is not None:
            self._attempts[run.sub.user_id] += 1
        return run.verdict if run else None

    def _emit(self, run_id: str, tool: str, result: dict) -> dict:
        self.on_event({"type": "tool_result", "run_id": run_id, "submission_id": run_id,
                       "tool": tool, "status": result.get("status", "ok")})
        return result

    async def get_user_status(self, run_id: str) -> dict:
        run = self._runs.get(run_id)
        if run is None:
            return self._emit(run_id, "get_user_status", _error("unknown run"))
        approved = self.store.approved_for(run.sub.user_id)
        return self._emit(run_id, "get_user_status", {
            "display_name": run.sub.display_name,
            "approved": approved is not None,
            "approved_reason": {"category": approved.category, "detail": approved.detail} if approved else None,
            "previous_attempts": self._attempts[run.sub.user_id],
        })

    async def list_approved_reasons(self, run_id: str) -> dict:
        run = self._runs.get(run_id)
        if run is None:
            return self._emit(run_id, "list_approved_reasons", _error("unknown run"))
        async with self._lock:
            run.seen_version = self.store.version
            reasons = [_public(r) for r in self.store.reasons()]
        return self._emit(run_id, "list_approved_reasons", {"version": run.seen_version, "reasons": reasons})

    async def approve_leave(
        self, run_id: str, *, when: str, duration: str, category: str, detail: str,
        reasonable: int, persuasive: int, creative: int, score_rationale: str,
        overall_comment: str, body: str, days: list[str] | None = None, rechecked_against: int | None = None,
    ) -> dict:
        async with self._lock:
            result = self._approve_locked(
                run_id, when=when, duration=duration, category=category, detail=detail,
                scores={"reasonable": reasonable, "persuasive": persuasive, "creative": creative},
                score_rationale=score_rationale, overall_comment=overall_comment, body=body,
                days=days, rechecked_against=rechecked_against,
            )
        return self._emit(run_id, "approve_leave", result)

    def _approve_locked(self, run_id, *, when, duration, category, detail, scores,
                        score_rationale, overall_comment, body, days, rechecked_against) -> dict:
        run = self._runs.get(run_id)
        if run is None:
            return _error("unknown run")
        if run.verdict is not None:
            return _error("a decision was already made for this request")
        if any(not isinstance(v, int) or not 1 <= v <= 10 for v in scores.values()):
            return _error("each score must be an integer from 1 to 10")
        if not days or any(d not in WEEKDAYS for d in days):
            return _error(f"days must be a non-empty list of: {', '.join(WEEKDAYS)}")
        days = [d for d in WEEKDAYS if d in days]
        if self.store.is_approved(run.sub.user_id):
            return {"status": "already_approved"}
        run.approve_calls += 1
        rechecked = run.conflict_version is not None and rechecked_against == run.conflict_version
        # One recheck is enough: after the agent compared against the reasons of its last conflict,
        # commit even if more arrived meanwhile. Waiting for a quiet moment livelocks during a burst.
        new = [] if rechecked else self.store.reasons_since(run.seen_version or 0)
        if new:
            if run.approve_calls >= MAX_APPROVE_CALLS:
                run.verdict = Verdict(approved=False, body=SYSTEM_DUPLICATE_BODY, reject_type="duplicate",
                                      reject_reason="多次與同時准假的理由衝突")
                return {"status": "rejected_by_system"}
            fresh = [r for r in new if r.version > (run.conflict_version or 0)] or new
            run.conflict_version = self.store.version
            return {"status": "conflict", "new_reasons": [_public(r) for r in fresh],
                    "checked_up_to": self.store.version}
        stored = self.store.approve(ApprovedReason(
            user_id=run.sub.user_id, display_name=run.sub.display_name, submission_id=run.sub.id,
            category=category, detail=detail, when=when, duration=duration,
            scores=scores, total=sum(scores.values()), version=0, days=days,
        ))
        run.verdict = Verdict(approved=True, body=body, reason=stored,
                              score_rationale=score_rationale, overall_comment=overall_comment)
        return {"status": "ok", "total": stored.total}

    async def reject_leave(self, run_id: str, *, reject_type: str, reason: str, body: str) -> dict:
        run = self._runs.get(run_id)
        if run is None:
            result = _error("unknown run")
        elif run.verdict is not None:
            result = _error("a decision was already made for this request")
        elif reject_type not in REJECT_TYPES:
            result = _error(f"reject_type must be one of {', '.join(REJECT_TYPES)}")
        else:
            run.verdict = Verdict(approved=False, body=body, reject_type=reject_type, reject_reason=reason)
            result = {"status": "ok"}
        return self._emit(run_id, "reject_leave", result)


def _public(r: ApprovedReason) -> dict:
    return {"version": r.version, "category": r.category, "detail": r.detail, "display_name": r.display_name}


def _run_id(ctx: Context) -> str:
    headers = ctx.headers or {}
    return headers.get("x-run-id") or headers.get("X-Run-Id") or ""


def build_mcp(tools: LeaveTools) -> MCPServer:
    server = MCPServer("leave")

    @server.tool()
    async def get_user_status(ctx: Context) -> str:
        """Get the requester's status: display name, whether they were already approved, and earlier attempts."""
        return json.dumps(await tools.get_user_status(_run_id(ctx)), ensure_ascii=False)

    @server.tool()
    async def list_approved_reasons(ctx: Context) -> str:
        """List every reason already approved for anyone (category, detail, who). Call before approving."""
        return json.dumps(await tools.list_approved_reasons(_run_id(ctx)), ensure_ascii=False)

    @server.tool()
    async def approve_leave(
        ctx: Context, when: str, duration: str, category: str, detail: str,
        reasonable: int, persuasive: int, creative: int, score_rationale: str,
        overall_comment: str, body: str, days: list[str], rechecked_against: int | None = None,
    ) -> str:
        """Approve the leave request and record the reason.

        when/duration: the requested time and length. category: broad reason class (e.g. 生病).
        detail: the specific reason (e.g. 吃過期鳳梨酥食物中毒). reasonable/persuasive/creative: integers 1-10.
        score_rationale: one sentence per score. overall_comment: 1-2 sentence 總評.
        body: reply text in Traditional Chinese, at most 300 characters, without the name, verdict or scores.
        days: the weekdays this leave covers on the Monday-to-Sunday demo calendar, from
        mon, tue, wed, thu, fri, sat, sun (at least one; a multi-day leave lists every day it covers).
        rechecked_against: after a "conflict" result, pass its checked_up_to once you confirmed no duplicate.
        Returns status ok | conflict | already_approved | rejected_by_system | error.
        """
        return json.dumps(await tools.approve_leave(
            _run_id(ctx), when=when, duration=duration, category=category, detail=detail,
            reasonable=reasonable, persuasive=persuasive, creative=creative,
            score_rationale=score_rationale, overall_comment=overall_comment, body=body,
            days=days, rechecked_against=rechecked_against,
        ), ensure_ascii=False)

    @server.tool()
    async def reject_leave(ctx: Context, reject_type: str, reason: str, body: str) -> str:
        """Reject the leave request.

        reject_type: one of missing_info, too_vague, not_logical, not_funny, duplicate, already_approved.
        reason: short internal reason. body: reply text in Traditional Chinese, at most 300 characters,
        telling the person what to fix, without their name or the verdict word.
        """
        return json.dumps(await tools.reject_leave(_run_id(ctx), reject_type=reject_type, reason=reason, body=body),
                          ensure_ascii=False)

    return server
