"""Small JSON files under DATA_DIR: settings, Tesla tokens and an event log. Writes are atomic."""

from __future__ import annotations

import json
import os
import secrets
import tempfile
import threading
from datetime import datetime
from pathlib import Path

from .config import DATA_DIR, TIMEZONE
from .rules import DEFAULT_SETTINGS

_lock = threading.Lock()


def _path(name: str) -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR / name


def _read(name: str, default):
    p = _path(name)
    if not p.exists():
        return default
    return json.loads(p.read_text())


def _write(name: str, data) -> None:
    p = _path(name)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=f".{name}.")
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=2)
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)


def load_settings() -> dict:
    with _lock:
        settings = {**DEFAULT_SETTINGS, **_read("settings.json", {})}
        if not settings["ntfy_topic"]:
            # A long random topic is what keeps an ntfy.sh topic private.
            settings["ntfy_topic"] = "smarana-" + secrets.token_urlsafe(18)
            _write("settings.json", settings)
        return settings


def save_settings(settings: dict) -> None:
    with _lock:
        _write("settings.json", settings)


def load_tokens() -> dict:
    with _lock:
        tokens = _read("tokens.json", {})
        if not tokens.get("refresh_token") and os.environ.get("TESLA_USER_REFRESH_TOKEN"):
            tokens = {"refresh_token": os.environ["TESLA_USER_REFRESH_TOKEN"], "access_token": os.environ.get("TESLA_USER_ACCESS_TOKEN", ""), "expires_at": 0}
            _write("tokens.json", tokens)
        return tokens


def save_tokens(tokens: dict) -> None:
    with _lock:
        _write("tokens.json", tokens)


def load_car_state() -> dict:
    with _lock:
        return _read("car_state.json", {})


def save_car_state(state: dict) -> None:
    """Persisted because the car only sends gear and plug state when they change: without this,
    a restart would leave them unknown (and reminders silent) until the next change."""
    with _lock:
        _write("car_state.json", state)


def log_event(kind: str, text: str) -> None:
    line = json.dumps({"at": datetime.now(TIMEZONE).isoformat(timespec="seconds"), "kind": kind, "text": text})
    with _lock, _path("events.jsonl").open("a") as f:
        f.write(line + "\n")


def recent_events(limit: int = 20) -> list[dict]:
    p = _path("events.jsonl")
    if not p.exists():
        return []
    lines = p.read_text().splitlines()[-limit:]
    return [json.loads(x) for x in reversed(lines)]
