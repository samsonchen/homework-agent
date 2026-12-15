from homework_agent.messages import MAX_LEN, NON_TEXT_TEXT, fallback_text, format_verdict
from homework_agent.models import ApprovedReason, Verdict


def approved_verdict(body, scores, total, overall):
    reason = ApprovedReason("u1", "小明", "s1", "生病", "流感", "明天", "一天", scores, total, 1)
    return Verdict(approved=True, body=body, reason=reason, score_rationale="r", overall_comment=overall)


def test_approved_layout():
    out = format_verdict("小明", approved_verdict("准了。", {"reasonable": 7, "persuasive": 8, "creative": 9}, 24, "好樣的"))
    assert out.splitlines()[0] == "小明，准假"
    assert "合理性 7/10｜說服力 8/10｜創新性 9/10" in out
    assert "總分 24/30" in out and "總評：好樣的" in out


def test_rejected_has_no_scores():
    out = format_verdict("小明", Verdict(approved=False, body="缺請假時間。", reject_type="missing_info", reject_reason="缺時間"))
    assert out.startswith("小明，駁回\n\n缺請假時間。") and "總分" not in out


def test_truncated_to_max_len():
    assert len(format_verdict("小明", Verdict(approved=False, body="哈" * 5000, reject_type="not_funny"))) == MAX_LEN


def test_fixed_strings():
    assert NON_TEXT_TEXT == "請用文字送出請假信"
    assert fallback_text("小明").startswith("小明，") and "沒有審到" in fallback_text("小明")
