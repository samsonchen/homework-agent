# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project status

Greenfield: no code, build, or test tooling exists yet. The spec is `docs/requirements.md` (Traditional Chinese, with the event poster at `docs/poster.jpeg`). Read it before designing anything. The `.gitignore` is the standard Python template, so Python is the expected stack. Update this file with real build, run, and test commands once they exist.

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

- User-facing text (LINE replies, dashboard, PDF, docs) is Traditional Chinese (Taiwan). Never use Simplified Chinese.
- LINE channel secrets, access tokens, LLM API keys, and Cloudflare tunnel credentials must never be committed. Keep them in `.env` (already gitignored) or in files outside the repo.
