# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Docs

Read these before designing or changing anything (all Traditional Chinese):
- `docs/requirements.md`: the original requirements (event poster at `docs/poster.jpeg`).
- `docs/specifications.md`: settled design decisions. It takes precedence over the summary below.
- `docs/scoring.md`: the approval and scoring rubric. It is appended to `prompts/system.md` to form the agent's system prompt, so edits to either change agent behavior.
- `docs/operation.md`, `docs/line-oa-setup.md`, `docs/line-integration.md`: operator guides.
- `docs/superpowers/plans/2026-12-15-leave-agent.md`: the implementation plan.

## Commands

```
uv sync                                    # install
uv run pytest -q                           # all tests
uv run pytest tests/test_pipeline.py::test_late_result_is_pushed -q   # one test
uv run homework-agent --tunnel-config ~/.cloudflared/homework-agent.yml [--reset] [--simulator]
```

`--simulator` adds a form to the dashboard that sends requests through the real agent without LINE. For a local run without LINE credentials, set `LINE_CHANNEL_SECRET=dummy LINE_CHANNEL_ACCESS_TOKEN=dummy` in the environment. The dashboard is at `http://localhost:8010/` (port comes from the tunnel YAML's ingress). Runtime files: `data/state.json` (delete to reset), `data/events.jsonl`, `data/cloudflared.log`, `reports/*.pdf`.

## Architecture

One FastAPI process (`src/homework_agent/app.py`) serves the LINE webhook, the dashboard (`static/index.html`, fed by SSE from `/events`), and an in-process MCP server mounted at `/mcp`. For each text message, `pipeline.py` starts one `claude -p` subprocess (`agent.py`) with isolated settings and no built-in tools. The subprocess calls the MCP tools in `tools.py` over HTTP, and an `X-Run-Id` header ties each call to its submission. The agent must end with `approve_leave` or `reject_leave`. `approve_leave` commits under a lock and returns `conflict` if another reason was approved after the agent last listed them. The pipeline then sends exactly one LINE message: a reply if within `REPLY_DEADLINE_SECONDS`, else one push. Every step is an event dict appended to `events.jsonl` and broadcast to the dashboard; the dashboard and `report.py` rebuild their state by folding those events. `cli.py` wires everything, starts and stops `cloudflared`, and on Ctrl+C drains running agents, writes the PDF, and stops the tunnel (`QuietServer` keeps uvicorn from re-raising SIGINT, which would cancel that cleanup).

## What this is

A live demo for the claude.formosa AI meetup on 2026-12-16, showing an audience what an "agent" is. It is a humorous leave-request (請假) judge that ~30 attendees talk to through a LINE Official Account.

Flow: LINE user → LINE Messaging API webhook → Cloudflare Named Tunnel → local agent → LLM judges the request → one LINE reply, plus a live update on a projected browser page.

## Required behavior (from the spec)

Judging rules:
- A complete request must state **when**, **how long**, and **why**. If any is missing, reject and say what is missing.
- The reason must be funny and internally logical, but it does not need to be realistic. Not funny is a valid reason to reject.
- Reasons are judged at a fine-grained level: "sick" alone is rejected with a request to name the illness. Approved reasons are stored at that same detail.
- Uniqueness across all users: a reason that was already approved for anyone cannot be approved again.
- One approval per LINE account: later requests from an approved user are rejected.
- Rejections must explain why. Approvals must include a score based on reasonableness, persuasiveness, and creativity, the reasoning behind the score, and an overall comment.

System constraints:
- **One LINE message per user submission**, to control LINE OA cost. Prefer the reply API, whose reply token must be used within about 1 minute. Fall back to the push API only when the deadline is missed (the free tier is 200 pushes a month). The LLM call therefore has a latency budget well under 60 s.
- The approved-reasons store is a file. Deleting it resets the demo.
- A browser dashboard, meant for projection, updates automatically while the agent runs. It shows each user's text, the agent's reply, the score, the overall comment, and approved or rejected.
- The agent starts the Cloudflare Named Tunnel itself. The tunnel's YAML config path is passed as a runtime argument.
- On shutdown, if any submissions arrived, generate a summary PDF report.

Required documentation, because the presenter is new to LINE:
1. How to create a new LINE OA.
2. How to integrate the LINE OA with this agent (webhook URL, channel secret and access token).
3. How to start the agent and reset its data.

## Conventions

- User-facing text (LINE replies, dashboard, PDF) is Traditional Chinese (Taiwan). Never use Simplified Chinese.
- Document language: high-level documents (requirements, specifications, setup and operation guides, README) are written in Traditional Chinese (Taiwan). Implementation-level documents (design notes, code comments, API and module docs, implementation plans) may be written in English.
- LINE channel secrets, access tokens, LLM API keys, and Cloudflare tunnel credentials must never be committed. Keep them in `.env` (already gitignored) or in files outside the repo.
