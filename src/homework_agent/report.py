"""PDF summary report written on shutdown."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

DEFAULT_FONT = Path("/System/Library/Fonts/STHeiti Medium.ttc")
REJECT_LABELS = {
    "missing_info": "資訊不完整", "too_vague": "不夠具體", "not_logical": "不合邏輯",
    "not_funny": "不夠好笑", "duplicate": "理由重複", "already_approved": "已經准過假",
}


WEEKDAY_CHARS = {"mon": "一", "tue": "二", "wed": "三", "thu": "四", "fri": "五", "sat": "六", "sun": "日"}


def weekday_label(days: list[str] | None) -> str:
    chars = [WEEKDAY_CHARS[d] for d in days or [] if d in WEEKDAY_CHARS]
    return "星期" + "、".join(chars) if chars else ""


@dataclass
class Summary:
    total: int = 0
    approved_count: int = 0
    rejected_count: int = 0
    push_count: int = 0
    approved: list[dict] = field(default_factory=list)  # sorted by total, descending
    rejected: list[dict] = field(default_factory=list)


def summarize(events: list[dict]) -> Summary:
    subs: dict[str, dict] = {}
    for e in events:
        sid = e.get("submission_id")
        if e.get("type") == "submission_received":
            subs[sid] = {"display_name": e.get("display_name"), "text": e.get("text")}
        elif sid in subs and e.get("type") == "verdict":
            subs[sid]["verdict"] = e
        elif sid in subs and e.get("type") == "message_sent":
            subs[sid]["method"] = e.get("method")
    s = Summary(total=len(subs), push_count=sum(1 for v in subs.values() if v.get("method") == "push"))
    for v in subs.values():
        verdict = v.get("verdict")
        if not verdict:
            continue
        row = {**verdict, "text": v["text"], "display_name": v["display_name"]}
        (s.approved if verdict.get("approved") else s.rejected).append(row)
    s.approved.sort(key=lambda r: r.get("total") or 0, reverse=True)
    s.approved_count, s.rejected_count = len(s.approved), len(s.rejected)
    return s


def build_report(events: list[dict], out_dir: Path, now: datetime, font_path: Path = DEFAULT_FONT) -> Path | None:
    s = summarize(events)
    if s.total == 0:
        return None
    if "ReportCJK" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("ReportCJK", str(font_path), subfontIndex=0))
    title = ParagraphStyle("t", fontName="ReportCJK", fontSize=22, leading=30, spaceAfter=4 * mm)
    h2 = ParagraphStyle("h", fontName="ReportCJK", fontSize=15, leading=22, spaceBefore=6 * mm, spaceAfter=2 * mm)
    body = ParagraphStyle("b", fontName="ReportCJK", fontSize=10, leading=15)
    small = ParagraphStyle("s", parent=body, fontSize=9, leading=13)

    def p(text, style=body):
        return Paragraph(_esc(_clip(text)), style)

    def table(rows, widths):
        t = Table(rows, colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle([
            ("FONTNAME", (0, 0), (-1, -1), "ReportCJK"),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e3ede1")),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#9fb3ad")),
        ]))
        return t

    story = [
        p("天天請假人資長 請假報告", title),
        p(f"產生時間：{now:%Y-%m-%d %H:%M}"),
        Spacer(1, 4 * mm),
        table([[p("送出數"), p("准假數"), p("駁回數"), p("push 數")],
               [p(s.total), p(s.approved_count), p(s.rejected_count), p(s.push_count)]], [40 * mm] * 4),
        p("准假排行榜", h2),
    ]
    if s.approved:
        story.append(table([[p("名次"), p("名字"), p("總分")]] +
                           [[p(i + 1), p(r["display_name"]), p(f"{r['total']}/30")] for i, r in enumerate(s.approved)],
                           [20 * mm, 100 * mm, 40 * mm]))
        story.append(p("准假明細", h2))
        rows = [[p("名字"), p("請假信"), p("時間／時長／理由"), p("分數"), p("評語")]]
        for r in s.approved:
            sc = r.get("scores") or {}
            rows.append([
                p(r["display_name"]), p(r["text"], small),
                p(f"{r.get('when')}／{r.get('duration')}（{weekday_label(r.get('days'))}）／{r.get('category')}：{r.get('detail')}", small),
                Paragraph(f"合理 {sc.get('reasonable')}<br/>說服 {sc.get('persuasive')}<br/>"
                          f"創新 {sc.get('creative')}<br/>總分 {r.get('total')}", small),
                p(f"{r.get('score_rationale') or ''}\n總評：{r.get('overall_comment') or ''}", small),
            ])
        story.append(table(rows, [22 * mm, 48 * mm, 38 * mm, 20 * mm, 52 * mm]))
    else:
        story.append(p("沒有人准假。"))
    story.append(p("駁回明細", h2))
    if s.rejected:
        story.append(table([[p("名字"), p("請假信"), p("駁回原因")]] + [
            [p(r["display_name"]), p(r["text"], small),
             p(f"{REJECT_LABELS.get(r.get('reject_type'), r.get('reject_type'))}：{r.get('reject_reason') or ''}", small)]
            for r in s.rejected], [25 * mm, 85 * mm, 70 * mm]))
    else:
        story.append(p("沒有駁回。"))

    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"請假報告-{now:%Y%m%d-%H%M}.pdf"
    SimpleDocTemplate(str(out), pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
                      topMargin=15 * mm, bottomMargin=15 * mm, title="請假報告").build(story)
    return out


MAX_CELL_CHARS = 300


def _clip(value) -> str:
    text = str(value if value is not None else "")
    return text if len(text) <= MAX_CELL_CHARS else text[:MAX_CELL_CHARS] + "…"


def _esc(value) -> str:
    text = str(value if value is not None else "")
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br/>")
