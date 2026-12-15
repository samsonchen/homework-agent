import pytest

from homework_agent.config import ConfigError, TunnelInfo, load_settings, parse_tunnel_config


def test_defaults_applied():
    s = load_settings({"LINE_CHANNEL_SECRET": "s", "LINE_CHANNEL_ACCESS_TOKEN": "t"})
    assert s.claude_model == "claude-sonnet-5-5"
    assert s.max_concurrency == 10
    assert s.reply_deadline_seconds == 50
    assert s.agent_timeout_seconds == 120
    assert s.oa_qr_image is None and s.oa_id is None


def test_missing_required_lists_all():
    with pytest.raises(ConfigError) as e:
        load_settings({})
    assert "LINE_CHANNEL_SECRET" in str(e.value) and "LINE_CHANNEL_ACCESS_TOKEN" in str(e.value)


def test_parse_tunnel(tmp_path):
    p = tmp_path / "t.yml"
    p.write_text(
        "tunnel: abc\ningress:\n  - hostname: leave.example.com\n    service: http://localhost:8123\n"
        "  - service: http_status:404\n"
    )
    assert parse_tunnel_config(p) == TunnelInfo("leave.example.com", 8123)


def test_tunnel_without_local_service(tmp_path):
    p = tmp_path / "t.yml"
    p.write_text("ingress:\n  - service: http_status:404\n")
    with pytest.raises(ConfigError):
        parse_tunnel_config(p)
