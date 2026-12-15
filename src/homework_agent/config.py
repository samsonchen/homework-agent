"""Settings from the environment and Cloudflare tunnel config parsing."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import yaml


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    line_channel_secret: str
    line_channel_access_token: str
    claude_model: str
    max_concurrency: int
    reply_deadline_seconds: float
    agent_timeout_seconds: float
    oa_qr_image: Path | None
    oa_id: str | None


REQUIRED = ("LINE_CHANNEL_SECRET", "LINE_CHANNEL_ACCESS_TOKEN")


def load_settings(env: Mapping[str, str]) -> Settings:
    missing = [k for k in REQUIRED if not env.get(k)]
    if missing:
        raise ConfigError(f"Missing required settings in .env: {', '.join(missing)}")
    qr = env.get("OA_QR_IMAGE") or None
    return Settings(
        line_channel_secret=env["LINE_CHANNEL_SECRET"],
        line_channel_access_token=env["LINE_CHANNEL_ACCESS_TOKEN"],
        claude_model=env.get("CLAUDE_MODEL") or "claude-sonnet-5-5",
        max_concurrency=int(env.get("MAX_CONCURRENCY") or 10),
        reply_deadline_seconds=float(env.get("REPLY_DEADLINE_SECONDS") or 50),
        agent_timeout_seconds=float(env.get("AGENT_TIMEOUT_SECONDS") or 120),
        oa_qr_image=Path(qr).expanduser() if qr else None,
        oa_id=env.get("OA_ID") or None,
    )


@dataclass(frozen=True)
class TunnelInfo:
    hostname: str
    port: int


_LOCAL_SERVICE = re.compile(r"^https?://(localhost|127\.0\.0\.1):(\d+)/?$")


def parse_tunnel_config(path: Path) -> TunnelInfo:
    try:
        data = yaml.safe_load(Path(path).expanduser().read_text())
    except (OSError, yaml.YAMLError) as e:
        raise ConfigError(f"Cannot read tunnel config {path}: {e}") from e
    for entry in (data or {}).get("ingress") or []:
        m = _LOCAL_SERVICE.match(str(entry.get("service", "")))
        if m and entry.get("hostname"):
            return TunnelInfo(entry["hostname"], int(m.group(2)))
    raise ConfigError(f"No ingress entry with a hostname and a local http service in {path}")
