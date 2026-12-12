"""The M6 -> M3 self-call must target the port the API really listens on."""
import importlib

import app.core.config as config_module


def _settings(monkeypatch, **env):
    for key in ("PORT", "MODULE3_API_BASE_URL"):
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    reloaded = importlib.reload(config_module)
    return reloaded.Settings(_env_file=None)


def test_default_follows_port_env(monkeypatch):
    try:
        assert _settings(monkeypatch, PORT="10000").MODULE3_API_BASE_URL == "http://127.0.0.1:10000"
    finally:
        monkeypatch.undo()
        importlib.reload(config_module)


def test_default_is_8000_without_port(monkeypatch):
    try:
        assert _settings(monkeypatch).MODULE3_API_BASE_URL == "http://127.0.0.1:8000"
    finally:
        monkeypatch.undo()
        importlib.reload(config_module)


def test_explicit_setting_wins(monkeypatch):
    try:
        s = _settings(monkeypatch, PORT="10000", MODULE3_API_BASE_URL="http://m3.internal:9")
        assert s.MODULE3_API_BASE_URL == "http://m3.internal:9"
    finally:
        monkeypatch.undo()
        importlib.reload(config_module)
