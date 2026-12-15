import json

import pytest

from homework_agent.agent import (
    AgentStep, build_command, build_system_prompt, build_user_prompt, parse_stream_line, run_agent, write_mcp_config,
)
from homework_agent.config import load_settings
from homework_agent.models import Submission


@pytest.fixture
def settings():
    return load_settings({"LINE_CHANNEL_SECRET": "s", "LINE_CHANNEL_ACCESS_TOKEN": "t", "CLAUDE_MODEL": "claude-opus-5-5"})


def test_command_flags(settings, tmp_path):
    cmd = build_command(settings, "hi", tmp_path / "s.md", tmp_path / "m.json")
    assert cmd[:3] == ["claude", "-p", "hi"]
    for flag in ["--strict-mcp-config", "--no-session-persistence", "--verbose"]:
        assert flag in cmd
    assert cmd[cmd.index("--tools") + 1] == ""
    assert cmd[cmd.index("--setting-sources") + 1] == ""
    assert cmd[cmd.index("--allowedTools") + 1] == "mcp__leave__*"
    assert cmd[cmd.index("--output-format") + 1] == "stream-json"
    assert cmd[cmd.index("--model") + 1] == "claude-opus-5-5"
    assert cmd[cmd.index("--system-prompt-file") + 1] == str(tmp_path / "s.md")
    assert cmd[cmd.index("--mcp-config") + 1] == str(tmp_path / "m.json")


def test_mcp_config(tmp_path):
    cfg = json.loads(write_mcp_config(tmp_path, 8123, "r1").read_text())
    assert cfg["mcpServers"]["leave"]["headers"]["X-Run-Id"] == "r1"
    assert cfg["mcpServers"]["leave"]["url"] == "http://127.0.0.1:8123/mcp/"
    assert cfg["mcpServers"]["leave"]["type"] == "http"


def test_system_prompt_concatenates(tmp_path):
    (tmp_path / "system.md").write_text("角色")
    (tmp_path / "scoring.md").write_text("標準")
    out = build_system_prompt(tmp_path, tmp_path / "scoring.md", tmp_path / "out.md")
    assert out.read_text() == "角色\n\n標準"


def test_user_prompt_wraps_text():
    sub = Submission("s1", "u1", "小明", "我要請假", 0.0, "2026-12-16T19:00:00+08:00", "rt", "line")
    p = build_user_prompt(sub)
    assert "小明" in p and "<leave_request>\n我要請假\n</leave_request>" in p


def test_parse_tool_use():
    line = json.dumps({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "mcp__leave__get_user_status", "input": {}}]}})
    assert parse_stream_line(line) == [AgentStep("tool_call", "get_user_status", "{}")]


def test_parse_ignores_garbage():
    assert parse_stream_line("not json") == []
    assert parse_stream_line(json.dumps({"type": "result"})) == []
    assert parse_stream_line(json.dumps([1, 2])) == []


async def test_run_agent_timeout():
    out = await run_agent(["sleep", "5"], lambda s: None, timeout=0.2)
    assert out.timed_out and not out.ok


async def test_run_agent_streams_steps():
    line = json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "嗯"}]}}, ensure_ascii=False)
    steps = []
    out = await run_agent(["printf", line + "\n"], steps.append, timeout=5)
    assert out.ok and steps[0].detail == "嗯"


async def test_run_agent_nonzero_exit():
    out = await run_agent(["false"], lambda s: None, timeout=5)
    assert not out.ok and not out.timed_out and out.error


async def test_run_agent_child_in_own_session(tmp_path):
    # Terminal Ctrl+C must not reach the claude child: it runs in its own session.
    import os
    out_file = tmp_path / "sid"
    out = await run_agent(["sh", "-c", f"ps -o sess= -p $$ > {out_file}; ps -o pgid= -p $$ >> {out_file}"],
                          lambda s: None, timeout=5)
    pgid = int(out_file.read_text().split()[-1])
    assert out.ok and pgid != os.getpgid(0)


def test_user_prompt_states_weekday():
    sub = Submission("s1", "u1", "小明", "明天請假", 0.0, "2026-12-16T19:00:00+08:00", "rt", "line")
    assert "星期三" in build_user_prompt(sub)
