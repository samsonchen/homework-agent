"""Runs one claude -p process per submission and relays its stream-json steps."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

from .config import Settings
from .models import Submission

TOOL_PREFIX = "mcp__leave__"


def build_system_prompt(prompts_dir: Path, scoring_md: Path, out: Path) -> Path:
    text = (Path(prompts_dir) / "system.md").read_text(encoding="utf-8").rstrip()
    text += "\n\n" + Path(scoring_md).read_text(encoding="utf-8")
    out.write_text(text, encoding="utf-8")
    return out


def write_mcp_config(dir: Path, port: int, run_id: str) -> Path:
    cfg = {"mcpServers": {"leave": {
        "type": "http",
        "url": f"http://127.0.0.1:{port}/mcp/",
        "headers": {"X-Run-Id": run_id},
    }}}
    path = Path(dir) / f"mcp-{run_id}.json"
    path.write_text(json.dumps(cfg), encoding="utf-8")
    return path


WEEKDAY_NAMES = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")


def build_user_prompt(sub: Submission) -> str:
    try:
        weekday = WEEKDAY_NAMES[datetime.fromisoformat(sub.received_wall).weekday()]
    except ValueError:
        weekday = ""
    return (
        f"請假人顯示名稱：{sub.display_name}\n"
        f"收到時間：{sub.received_wall}（今天是{weekday}）\n"
        f"請假信內容如下：\n<leave_request>\n{sub.text}\n</leave_request>"
    )


def build_command(settings: Settings, user_prompt: str, system_prompt: Path, mcp_config: Path) -> list[str]:
    return [
        "claude", "-p", user_prompt,
        "--model", settings.claude_model,
        "--system-prompt-file", str(system_prompt),
        "--mcp-config", str(mcp_config), "--strict-mcp-config",
        "--setting-sources", "",
        "--tools", "",
        "--allowedTools", f"{TOOL_PREFIX}*",
        "--no-session-persistence",
        "--output-format", "stream-json", "--verbose",
    ]


@dataclass
class AgentStep:
    kind: Literal["tool_call", "text"]
    name: str | None
    detail: str


def parse_stream_line(line: str) -> list[AgentStep]:
    try:
        msg = json.loads(line)
    except ValueError:
        return []
    if not isinstance(msg, dict) or msg.get("type") != "assistant":
        return []
    steps = []
    for block in (msg.get("message") or {}).get("content") or []:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "tool_use":
            name = str(block.get("name", "")).removeprefix(TOOL_PREFIX)
            steps.append(AgentStep("tool_call", name, json.dumps(block.get("input", {}), ensure_ascii=False)))
        elif block.get("type") == "text" and block.get("text", "").strip():
            steps.append(AgentStep("text", None, block["text"].strip()))
    return steps


@dataclass
class AgentOutcome:
    ok: bool
    timed_out: bool
    error: str | None


async def run_agent(cmd: list[str], on_step: Callable[[AgentStep], None], timeout: float,
                    cwd: Path | None = None) -> AgentOutcome:
    proc = await asyncio.create_subprocess_exec(
        *cmd, cwd=cwd, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, limit=10 * 1024 * 1024,
        start_new_session=True,  # keep terminal Ctrl+C away from the agent so shutdown can let it finish
    )

    async def pump() -> None:
        assert proc.stdout is not None
        async for raw in proc.stdout:
            for step in parse_stream_line(raw.decode("utf-8", errors="replace")):
                on_step(step)
        await proc.wait()

    try:
        await asyncio.wait_for(pump(), timeout)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        return AgentOutcome(ok=False, timed_out=True, error="timeout")
    except asyncio.CancelledError:
        proc.kill()
        raise
    if proc.returncode != 0:
        err = (await proc.stderr.read()).decode("utf-8", errors="replace")[-500:] if proc.stderr else ""
        return AgentOutcome(ok=False, timed_out=False, error=f"exit {proc.returncode}: {err}".strip())
    return AgentOutcome(ok=True, timed_out=False, error=None)
