"""FastAPI app: LINE webhook, dashboard (SSE), simulator, and the in-process MCP endpoint."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import uuid
from datetime import datetime
from pathlib import Path
import time

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel

from .config import Settings
from .dashboard import Broadcaster
from .line_client import EventDeduper, LineEvent, parse_events, verify_signature
from .messages import NON_TEXT_TEXT
from .models import Submission
from .store import EventLog

log = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"


class SimulateIn(BaseModel):
    display_name: str
    text: str


def _now_wall() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def create_app(*, settings: Settings, pipeline, line, log: EventLog, broadcaster: Broadcaster,
               mcp, simulator: bool) -> FastAPI:
    mcp_app = mcp.streamable_http_app(streamable_http_path="/", stateless_http=True)
    deduper = EventDeduper()
    background: set[asyncio.Task] = set()

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        async with mcp.session_manager.run():
            yield

    app = FastAPI(lifespan=lifespan)

    def spawn(coro) -> None:
        task = asyncio.create_task(coro)
        background.add(task)
        task.add_done_callback(background.discard)

    async def handle(ev: LineEvent, received_at: float) -> None:
        try:
            if ev.kind == "text" and ev.user_id:
                name = await line.display_name(ev.user_id)
                pipeline.submit(Submission(
                    id=uuid.uuid4().hex[:8], user_id=ev.user_id, display_name=name, text=ev.text or "",
                    received_at=received_at, received_wall=_now_wall(), reply_token=ev.reply_token, source="line",
                ))
            elif ev.kind == "non_text" and ev.reply_token:
                await line.reply(ev.reply_token, NON_TEXT_TEXT)
        except Exception:
            logging.getLogger(__name__).exception("webhook event handling failed")

    @app.post("/webhook")
    async def webhook(request: Request):
        received_at = time.monotonic()
        body = await request.body()
        if not verify_signature(settings.line_channel_secret, body, request.headers.get("X-Line-Signature", "")):
            return Response(status_code=400)
        for ev in parse_events(body):
            if ev.event_id and deduper.seen(ev.event_id):
                continue
            spawn(handle(ev, received_at))
        return Response(status_code=200)

    @app.get("/events")
    async def events(request: Request):
        async def stream():
            live = broadcaster.subscribe()
            # Subscribe before replaying so nothing published in between is lost.
            next_live = asyncio.ensure_future(live.__anext__())
            try:
                for e in log.read_all():
                    yield f"data: {json.dumps(e, ensure_ascii=False)}\n\n"
                while True:
                    done, _ = await asyncio.wait({next_live}, timeout=15)
                    if await request.is_disconnected():
                        break
                    if not done:
                        yield ": ping\n\n"
                        continue
                    yield f"data: {json.dumps(next_live.result(), ensure_ascii=False)}\n\n"
                    next_live = asyncio.ensure_future(live.__anext__())
            finally:
                next_live.cancel()
                await live.aclose()
        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/api/config")
    async def config():
        has_qr = bool(settings.oa_qr_image and settings.oa_qr_image.is_file())
        return {"oa_id": settings.oa_id, "has_qr": has_qr, "simulator": simulator}

    @app.get("/qr")
    async def qr():
        if settings.oa_qr_image and settings.oa_qr_image.is_file():
            return FileResponse(settings.oa_qr_image)
        return Response(status_code=404)

    if simulator:
        @app.post("/api/simulate")
        async def simulate(data: SimulateIn):
            name = data.display_name.strip() or "模擬同學"
            ok = pipeline.submit(Submission(
                id=uuid.uuid4().hex[:8], user_id=f"sim-{name}", display_name=name, text=data.text,
                received_at=time.monotonic(), received_wall=_now_wall(), reply_token=None, source="sim",
            ))
            return JSONResponse({"accepted": ok})

    @app.get("/")
    async def index():
        return HTMLResponse((STATIC / "index.html").read_text(encoding="utf-8"))

    app.mount("/mcp", mcp_app)
    return app
