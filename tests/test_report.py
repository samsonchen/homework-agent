from datetime import datetime

from homework_agent.report import build_report, summarize

SAMPLE_EVENTS = [
    {"type": "submission_received", "submission_id": "a", "display_name": "阿珍", "text": "貓把鑰匙冰起來", "source": "line"},
    {"type": "verdict", "submission_id": "a", "display_name": "阿珍", "approved": True, "reject_type": None,
     "reject_reason": None, "body": "准了", "scores": {"reasonable": 8, "persuasive": 6, "creative": 7}, "total": 21,
     "score_rationale": "合理", "overall_comment": "好", "category": "寵物", "detail": "貓冰鑰匙",
     "when": "12/20 早上", "duration": "半天"},
    {"type": "message_sent", "submission_id": "a", "method": "push", "elapsed_seconds": 55.0, "text": "x"},
    {"type": "submission_received", "submission_id": "b", "display_name": "小華", "text": "我生病", "source": "line"},
    {"type": "verdict", "submission_id": "b", "display_name": "小華", "approved": False, "reject_type": "too_vague",
     "reject_reason": "沒說什麼病", "body": "請說病名", "scores": None, "total": None, "score_rationale": None,
     "overall_comment": None, "category": None, "detail": None, "when": None, "duration": None},
    {"type": "message_sent", "submission_id": "b", "method": "reply", "elapsed_seconds": 8.0, "text": "y"},
    {"type": "submission_ignored", "submission_id": "c", "display_name": "小華", "text": "再一次"},
]


def test_no_submissions_no_report(tmp_path):
    assert build_report([], tmp_path, datetime(2026, 12, 16, 20, 5)) is None


def test_summarize_counts():
    s = summarize(SAMPLE_EVENTS)
    assert (s.total, s.approved_count, s.rejected_count, s.push_count) == (2, 1, 1, 1)
    assert [r["display_name"] for r in s.approved] == ["阿珍"]
    assert s.rejected[0]["reject_reason"] == "沒說什麼病"


def test_report_written(tmp_path):
    out = build_report(SAMPLE_EVENTS, tmp_path, datetime(2026, 12, 16, 20, 5))
    assert out.name == "請假報告-20261216-2005.pdf"
    assert out.read_bytes()[:4] == b"%PDF"


def test_very_long_text_still_builds(tmp_path):
    events = [dict(e) for e in SAMPLE_EVENTS]
    events[3]["text"] = "哈" * 5000
    events[4]["reject_reason"] = "長" * 3000
    out = build_report(events, tmp_path, datetime(2026, 12, 16, 20, 6))
    assert out.read_bytes()[:4] == b"%PDF"


def test_weekday_label():
    from homework_agent.report import weekday_label
    assert weekday_label(["wed", "thu"]) == "星期三、四"
    assert weekday_label([]) == ""
    assert weekday_label(None) == ""
