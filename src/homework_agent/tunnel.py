"""Start and stop the Cloudflare Named Tunnel."""

from __future__ import annotations

import subprocess
from pathlib import Path


def start_tunnel(config: Path, log_path: Path) -> subprocess.Popen:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log = log_path.open("ab")
    return subprocess.Popen(
        ["cloudflared", "tunnel", "--config", str(config), "run"],
        stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
        start_new_session=True,  # stopped by stop_tunnel, not by terminal Ctrl+C
    )


def stop_tunnel(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
