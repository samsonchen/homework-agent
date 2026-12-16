"""Entry point: uv run homework-agent --tunnel-config <yml> [--reset] [--simulator]"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import logging
import os
import shutil
import signal
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import httpx
import uvicorn
from dotenv import load_dotenv

from .agent import build_command, build_system_prompt, build_user_prompt, run_agent, write_mcp_config
from .app import create_app
from .config import ConfigError, load_settings, parse_tunnel_config
from .dashboard import Broadcaster
from .line_client import LineClient
from .pipeline import Pipeline
from .store import EventLog, StateStore
from .tools import LeaveTools, build_mcp
from .tunnel import start_tunnel, stop_tunnel

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
REPORTS = ROOT / "reports"


class QuietServer(uvicorn.Server):
    """Ctrl+C starts a graceful stop instead of stopping uvicorn at once.

    The first SIGINT calls on_exit, which drains running agents while the server (and the MCP
    endpoint they need) keeps running, then sets should_exit. Later SIGINTs are ignored.
    uvicorn's own re-raise of the signal is suppressed because it would cancel our cleanup.
    """

    def __init__(self, config: uvicorn.Config, on_exit=None):
        super().__init__(config)
        self._on_exit = on_exit
        self._stopping = False

    def handle_exit(self, sig, frame) -> None:
        if self._stopping:
            print("Still stopping, please wait...", flush=True)
            return
        self._stopping = True
        if self._on_exit:
            self._on_exit()
        else:
            self.should_exit = True


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="homework-agent", description="天天請假人資長 LINE agent")
    p.add_argument("--tunnel-config", type=Path, required=True, help="Cloudflare Named Tunnel YAML")
    p.add_argument("--reset", action="store_true", help="delete data/state.json and data/events.jsonl first")
    p.add_argument("--simulator", action="store_true", help="show a simulator form on the dashboard")
    return p.parse_args(argv)


def reset_data(data_dir: Path) -> None:
    for name in ("state.json", "events.jsonl"):
        (data_dir / name).unlink(missing_ok=True)


def check_prerequisites() -> list[str]:
    return [f"`{tool}` not found on PATH" for tool in ("claude", "cloudflared") if shutil.which(tool) is None]


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    args = parse_args(sys.argv[1:] if argv is None else argv)
    load_dotenv(ROOT / ".env")
    try:
        settings = load_settings(os.environ)
        tunnel = parse_tunnel_config(args.tunnel_config)
    except ConfigError as e:
        sys.exit(f"Error: {e}")
    if settings.oa_qr_image and not settings.oa_qr_image.is_absolute():
        settings = dataclasses.replace(settings, oa_qr_image=ROOT / settings.oa_qr_image)
    problems = check_prerequisites()
    if problems:
        sys.exit("Error:\n" + "\n".join(f"  - {p}" for p in problems))
    if args.reset:
        reset_data(DATA)
        print("Data reset: deleted data/state.json and data/events.jsonl")
    asyncio.run(_serve(settings, tunnel, args))


async def _serve(settings, tunnel, args) -> None:
    work = Path(tempfile.mkdtemp(prefix="homework-agent-"))
    system_prompt = build_system_prompt(ROOT / "prompts", ROOT / "docs" / "scoring.md", work / "system.md")

    log = EventLog(DATA / "events.jsonl")
    broadcaster = Broadcaster()
    pipeline: Pipeline | None = None
    tools = LeaveTools(StateStore(DATA / "state.json"), on_event=lambda e: pipeline and pipeline.emit(e))
    http = httpx.AsyncClient()
    line = LineClient(settings.line_channel_access_token, http)

    async def agent(run_id, sub, on_step):
        cfg = write_mcp_config(work, tunnel.port, run_id)
        try:
            cmd = build_command(settings, build_user_prompt(sub), system_prompt, cfg)
            return await run_agent(cmd, on_step, settings.agent_timeout_seconds, cwd=work)
        finally:
            cfg.unlink(missing_ok=True)

    pipeline = Pipeline(settings, tools, log, line, agent, broadcaster.publish)
    app = create_app(settings=settings, pipeline=pipeline, line=line, log=log, broadcaster=broadcaster,
                     mcp=build_mcp(tools), simulator=args.simulator)

    proc = start_tunnel(args.tunnel_config, DATA / "cloudflared.log")
    print(f"\nDashboard:   http://localhost:{tunnel.port}/")
    print(f"Remote view: https://{tunnel.hostname}/")
    print(f"Webhook URL: https://{tunnel.hostname}/webhook")
    print(f"Model:       {settings.claude_model}")
    print("Press Ctrl+C to stop and write the PDF report.\n")
    loop = asyncio.get_running_loop()
    server: QuietServer

    async def graceful_stop() -> None:
        print("\nStopping: no new requests; waiting for running agents...", flush=True)
        pipeline.closing = True
        await pipeline.drain(settings.agent_timeout_seconds)
        broadcaster.close()
        server.should_exit = True

    def on_exit() -> None:
        # Called from a signal handler: hand the work to the event loop.
        loop.call_soon_threadsafe(lambda: asyncio.ensure_future(graceful_stop()))

    server = QuietServer(uvicorn.Config(app, host="127.0.0.1", port=tunnel.port, log_level="warning",
                                        timeout_graceful_shutdown=3), on_exit=on_exit)
    try:
        await server.serve()
    finally:
        signal.signal(signal.SIGINT, lambda *_: print("Still stopping, please wait...", flush=True))
        try:
            await pipeline.drain(settings.agent_timeout_seconds)
            _write_report(log)
        finally:
            stop_tunnel(proc)
            await http.aclose()
            shutil.rmtree(work, ignore_errors=True)
            print("Stopped.")


def _write_report(log: EventLog) -> None:
    try:
        from .report import build_report
    except ImportError:
        return
    try:
        path = build_report(log.read_all(), REPORTS, datetime.now())
    except Exception:
        logging.getLogger(__name__).exception("PDF report failed")
        return
    if path:
        print(f"Report: {path}")
