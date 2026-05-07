import json
import os
import sys
import urllib.error
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import tools.unified_memory_tool as um


class FakeResponse:
    def __init__(self, status, payload):
        self.status = status
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self):
        return json.dumps(self._payload).encode("utf-8")

    def close(self):
        pass


def test_load_config_reads_token_file_and_defaults(monkeypatch, tmp_path):
    token = tmp_path / "http.token"
    token.write_text("secret-token\n")
    monkeypatch.delenv("UNIFIED_MEMORY_HTTP_TOKEN", raising=False)
    monkeypatch.setenv("UNIFIED_MEMORY_HTTP_TOKEN_FILE", str(token))

    cfg = um.load_config()

    assert cfg.base_url == "http://127.0.0.1:8765"
    assert cfg.token == "secret-token"
    assert cfg.agent == "hermes"
    assert cfg.source == "hermes-cli"
    assert cfg.user_id == "karl"


def test_check_requirements_true_when_token_present(monkeypatch, tmp_path):
    token = tmp_path / "http.token"
    token.write_text("secret-token\n")
    monkeypatch.delenv("UNIFIED_MEMORY_HTTP_TOKEN", raising=False)
    monkeypatch.setenv("UNIFIED_MEMORY_HTTP_TOKEN_FILE", str(token))

    assert um.check_requirements() is True


def test_check_requirements_false_without_token(monkeypatch, tmp_path):
    monkeypatch.delenv("UNIFIED_MEMORY_HTTP_TOKEN", raising=False)
    monkeypatch.setenv("UNIFIED_MEMORY_HTTP_TOKEN_FILE", str(tmp_path / "missing.token"))

    assert um.check_requirements() is False


def test_store_adds_hermes_identity_and_posts_to_gateway(monkeypatch, tmp_path):
    token = tmp_path / "http.token"
    token.write_text("secret-token\n")
    monkeypatch.setenv("UNIFIED_MEMORY_HTTP_TOKEN_FILE", str(token))
    captured = {}

    def fake_urlopen(req, timeout):
        captured["url"] = req.full_url
        captured["timeout"] = timeout
        captured["headers"] = dict(req.header_items())
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return FakeResponse(200, {"ok": True, "id": "mem123"})

    with patch("tools.unified_memory_tool.urlopen", fake_urlopen):
        raw = um.unified_memory_store(
            content="Hermes remembers production detail",
            description="prod detail",
            type="project",
            project="infra",
            tags=["hermes"],
        )

    result = json.loads(raw)
    assert result["ok"] is True
    assert result["id"] == "mem123"
    assert captured["url"] == "http://127.0.0.1:8765/memory/store"
    assert captured["headers"]["Authorization"] == "Bearer secret-token"
    assert captured["body"]["agent"] == "hermes"
    assert captured["body"]["source"] == "hermes-cli"
    assert captured["body"]["user_id"] == "karl"
    assert captured["body"]["project"] == "infra"
    assert captured["body"]["tags"] == ["hermes"]


def test_search_posts_natural_query_to_gateway(monkeypatch, tmp_path):
    token = tmp_path / "http.token"
    token.write_text("secret-token\n")
    monkeypatch.setenv("UNIFIED_MEMORY_HTTP_TOKEN_FILE", str(token))
    captured = {}

    def fake_urlopen(req, timeout):
        captured["url"] = req.full_url
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return FakeResponse(200, {"ok": True, "results": [{"id": "m1"}], "count": 1})

    with patch("tools.unified_memory_tool.urlopen", fake_urlopen):
        raw = um.unified_memory_search("production memory gateway", project="infra", limit=3)

    result = json.loads(raw)
    assert result["count"] == 1
    assert captured["url"] == "http://127.0.0.1:8765/memory/search"
    assert captured["body"] == {
        "query": "production memory gateway",
        "limit": 3,
        "agent": "hermes",
        "source": "hermes-cli",
        "user_id": "karl",
        "device_id": "macbook-m3",
        "project": "infra",
        "min_score": 0.0,
    }


def test_recent_uses_query_params(monkeypatch, tmp_path):
    token = tmp_path / "http.token"
    token.write_text("secret-token\n")
    monkeypatch.setenv("UNIFIED_MEMORY_HTTP_TOKEN_FILE", str(token))
    captured = {}

    def fake_urlopen(req, timeout):
        captured["url"] = req.full_url
        return FakeResponse(200, {"ok": True, "results": [], "count": 0})

    with patch("tools.unified_memory_tool.urlopen", fake_urlopen):
        raw = um.unified_memory_recent(project="infra", limit=10)

    assert json.loads(raw)["ok"] is True
    from urllib.parse import parse_qs, urlparse
    parsed = urlparse(captured["url"])
    assert parsed.scheme == "http"
    assert parsed.netloc == "127.0.0.1:8765"
    assert parsed.path == "/memory/recent"
    assert parse_qs(parsed.query) == {
        "agent": ["hermes"],
        "source": ["hermes-cli"],
        "user_id": ["karl"],
        "device_id": ["macbook-m3"],
        "limit": ["10"],
        "project": ["infra"],
    }


def test_gateway_http_error_returns_json(monkeypatch, tmp_path):
    token = tmp_path / "http.token"
    token.write_text("secret-token\n")
    monkeypatch.setenv("UNIFIED_MEMORY_HTTP_TOKEN_FILE", str(token))

    def fake_urlopen(req, timeout):
        raise urllib.error.HTTPError(
            req.full_url,
            401,
            "Unauthorized",
            hdrs=None,
            fp=FakeResponse(401, {"ok": False, "error": "unauthorized"}),
        )

    with patch("tools.unified_memory_tool.urlopen", fake_urlopen):
        raw = um.unified_memory_search("x")

    result = json.loads(raw)
    assert result["ok"] is False
    assert result["status"] == 401
    assert result["error"] == "unauthorized"
