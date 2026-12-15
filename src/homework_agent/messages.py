"""Outbound LINE message text (Traditional Chinese)."""

from __future__ import annotations

from .models import Verdict

MAX_LEN = 1000
NON_TEXT_TEXT = "請用文字送出請假信"


def fallback_text(display_name: str) -> str:
    return f"{display_name}，人資長剛剛忙不過來，這封沒有審到，請再送一次。"


def format_verdict(display_name: str, v: Verdict) -> str:
    lines = [f"{display_name}，{'准假' if v.approved else '駁回'}", "", v.body.strip()]
    if v.approved and v.reason:
        s = v.reason.scores
        lines += [
            "",
            f"合理性 {s['reasonable']}/10｜說服力 {s['persuasive']}/10｜創新性 {s['creative']}/10",
            f"總分 {v.reason.total}/30",
            f"總評：{v.overall_comment or ''}",
        ]
    return "\n".join(lines)[:MAX_LEN]
