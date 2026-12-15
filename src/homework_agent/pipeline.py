"""Per-submission orchestration: in-flight guard, concurrency cap, agent run, one outbound message."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

from .agent import AgentOutcome, AgentStep
from .config import Settings
from .line_client import LineClient, LineError
from .messages import fallback_text, format_verdict
from .models import Submission, Verdict
from .store import EventLog
from .tools import LeaveTools

log = logging.getLogger(__name__)

AgentFn = Callable[[str, Submission, Callable[[AgentStep], None]], Awaitable[AgentOutcome]]


class Pipeline:
    def __init__(self, settings: Settings, tools: LeaveTools, log: EventLog, line: LineClient | None,
                 agent: AgentFn, publish: Callable[[dict], None], clock: Callable[[], float] = time.monotonic):
        self.settings = settings
        self.tools = tools
        self.log = log
        self.line = line
        self.agent = agent
        self.publish = publish
        self.clock = clock
        self._sem = asyncio.Semaphore(settings.max_concurrency)
        self._in_flight: set[str] = set()
        self._tasks: set[asyncio.Task] = set()
        self.closing = False  # set on shutdown: new submissions are dropped

    def emit(self, event: dict) -> None:
        self.publish(self.log.append(event))

    def submit(self, sub: Submission) -> bool:
        if self.closing:
            return False
        if sub.user_id in self._in_flight:
            self.emit({"type": "submission_ignored", "submission_id": sub.id, "display_name": sub.display_name,
                       "text": sub.text, "source": sub.source, "received_wall": sub.received_wall})
            return False
        self._in_flight.add(sub.user_id)
        self.emit({"type": "submission_received", "submission_id": sub.id, "user_id": sub.user_id,
                   "display_name": sub.display_name, "text": sub.text, "source": sub.source,
                   "received_wall": sub.received_wall})
        task = asyncio.create_task(self._process(sub))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return True

    async def drain(self, timeout: float) -> None:
        if not self._tasks:
            return
        done, pending = await asyncio.wait(set(self._tasks), timeout=timeout)
        for t in pending:
            t.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    async def _process(self, sub: Submission) -> None:
        try:
            verdict = await self._judge(sub)
            text = format_verdict(sub.display_name, verdict) if verdict else fallback_text(sub.display_name)
            await self._deliver(sub, text)
        except Exception:  # never let one submission take the server down
            log.exception("submission %s failed", sub.id)
        finally:
            self._in_flight.discard(sub.user_id)

    async def _judge(self, sub: Submission) -> Verdict | None:
        async with self._sem:
            self.emit({"type": "agent_started", "submission_id": sub.id})
            self.tools.register(sub.id, sub)
            outcome: AgentOutcome | None = None
            try:
                def on_step(step: AgentStep) -> None:
                    self.emit({"type": "agent_step", "submission_id": sub.id, "kind": step.kind,
                               "name": step.name, "detail": step.detail})
                outcome = await self.agent(sub.id, sub, on_step)
            except Exception as e:
                log.exception("agent crashed for %s", sub.id)
                outcome = AgentOutcome(ok=False, timed_out=False, error=str(e))
            finally:
                verdict = self.tools.pop_verdict(sub.id)
        if verdict is None:
            reason = "timeout" if outcome and outcome.timed_out else (
                "error" if outcome and not outcome.ok else "no_verdict")
            self.emit({"type": "agent_failed", "submission_id": sub.id, "reason": reason,
                       "error": outcome.error if outcome else None})
            return None
        r = verdict.reason
        self.emit({
            "type": "verdict", "submission_id": sub.id, "display_name": sub.display_name,
            "approved": verdict.approved, "reject_type": verdict.reject_type,
            "reject_reason": verdict.reject_reason, "body": verdict.body,
            "scores": r.scores if r else None, "total": r.total if r else None,
            "score_rationale": verdict.score_rationale, "overall_comment": verdict.overall_comment,
            "category": r.category if r else None, "detail": r.detail if r else None,
            "when": r.when if r else None, "duration": r.duration if r else None,
            "days": r.days if r else None,
        })
        return verdict

    async def _deliver(self, sub: Submission, text: str) -> None:
        elapsed = self.clock() - sub.received_at

        def sent(method: str) -> None:
            self.emit({"type": "message_sent", "submission_id": sub.id, "method": method,
                       "elapsed_seconds": round(elapsed, 1), "text": text})

        if sub.source == "sim" or self.line is None:
            sent("sim")
            return
        if sub.reply_token and elapsed < self.settings.reply_deadline_seconds:
            try:
                await self.line.reply(sub.reply_token, text)
                sent("reply")
                return
            except LineError as e:
                log.warning("reply failed for %s, pushing instead: %s", sub.id, e)
        try:
            await self.line.push(sub.user_id, text)
            sent("push")
        except LineError as e:
            self.emit({"type": "message_failed", "submission_id": sub.id, "method": "push", "error": str(e)})
