import shutil
from pathlib import Path

import signal

import uvicorn

from homework_agent.cli import QuietServer, check_prerequisites, parse_args, reset_data


def test_parse_args():
    a = parse_args(["--tunnel-config", "x.yml", "--reset"])
    assert a.tunnel_config == Path("x.yml") and a.reset and not a.simulator


def test_parse_args_simulator():
    assert parse_args(["--tunnel-config", "x.yml", "--simulator"]).simulator


def test_reset_data(tmp_path):
    (tmp_path / "state.json").write_text("{}")
    (tmp_path / "events.jsonl").write_text("")
    reset_data(tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_reset_data_missing_ok(tmp_path):
    reset_data(tmp_path / "nope")


def test_prereq_missing(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert len(check_prerequisites()) == 2


def test_prereq_ok(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: "/bin/" + name)
    assert check_prerequisites() == []


def test_first_sigint_starts_graceful_stop_without_exiting():
    calls = []
    server = QuietServer(uvicorn.Config(app=None), on_exit=lambda: calls.append(1))
    server.handle_exit(signal.SIGINT, None)
    assert calls == [1]
    assert not server.should_exit and server._captured_signals == []


def test_second_sigint_is_ignored():
    calls = []
    server = QuietServer(uvicorn.Config(app=None), on_exit=lambda: calls.append(1))
    server.handle_exit(signal.SIGINT, None)
    server.handle_exit(signal.SIGINT, None)
    assert calls == [1] and not server.should_exit
