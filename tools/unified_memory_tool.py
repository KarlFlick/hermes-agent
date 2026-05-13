"""Gitmas Memory gateway tools for Karl's shared memory setup.

These tools are intentionally a thin HTTP client. Storage/search logic lives in
the local Gitmas Memory gateway; UnifiedMemory is the internal engine behind
that gateway. Claude Code, Hermes, Codex, Pi, and scripts share one backend
contract.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from tools.registry import registry

DEFAULT_BASE_URL = "http://127.0.0.1:8765"
DEFAULT_TOKEN_FILE = os.path.expanduser("~/.claude/memory-server/http.token")  # legacy fallback; prefer GITMAS_* env/token paths
DEFAULT_AGENT = "hermes"
DEFAULT_SOURCE = "hermes-cli"
DEFAULT_USER_ID = "karl"
DEFAULT_DEVICE_ID = "macbook-m3"
DEFAULT_TIMEOUT = 10


@dataclass(frozen=True)
class UnifiedMemoryConfig:
    base_url: str
    token: str
    agent: str
    source: str
    user_id: str
    device_id: str
    timeout: float


def _read_token_file(path: str) -> str:
    try:
        return Path(path).expanduser().read_text().strip()
    except OSError:
        return ""


def load_config() -> UnifiedMemoryConfig:
    token_file = (
        os.environ.get("GITMAS_MEMORY_HTTP_TOKEN_FILE")
        or os.environ.get("GITMAS_HTTP_TOKEN_FILE")
        or os.environ.get("UNIFIED_MEMORY_HTTP_TOKEN_FILE")
        or DEFAULT_TOKEN_FILE
    )
    token = (
        os.environ.get("GITMAS_MEMORY_HTTP_TOKEN", "").strip()
        or os.environ.get("GITMAS_HTTP_TOKEN", "").strip()
        or os.environ.get("UNIFIED_MEMORY_HTTP_TOKEN", "").strip()
        or _read_token_file(token_file)
    )
    timeout_raw = os.environ.get("GITMAS_MEMORY_HTTP_TIMEOUT", os.environ.get("UNIFIED_MEMORY_HTTP_TIMEOUT", str(DEFAULT_TIMEOUT)))
    try:
        timeout = float(timeout_raw)
    except ValueError:
        timeout = float(DEFAULT_TIMEOUT)
    return UnifiedMemoryConfig(
        base_url=(
            os.environ.get("GITMAS_MEMORY_HTTP_URL")
            or os.environ.get("GITMAS_HTTP_URL")
            or os.environ.get("UNIFIED_MEMORY_HTTP_URL")
            or DEFAULT_BASE_URL
        ).rstrip("/"),
        token=token,
        agent=os.environ.get("GITMAS_AGENT_ID", os.environ.get("UNIFIED_MEMORY_AGENT", DEFAULT_AGENT)),
        source=os.environ.get("GITMAS_SOURCE", os.environ.get("UNIFIED_MEMORY_SOURCE", DEFAULT_SOURCE)),
        user_id=os.environ.get("GITMAS_USER_ID", os.environ.get("UNIFIED_MEMORY_USER_ID", DEFAULT_USER_ID)),
        device_id=os.environ.get("GITMAS_DEVICE_ID", os.environ.get("UNIFIED_MEMORY_DEVICE_ID", DEFAULT_DEVICE_ID)),
        timeout=timeout,
    )


def check_requirements() -> bool:
    """Expose tools only when a token is configured.

    The gateway itself may be temporarily down; the tools should still be
    visible if credentials are configured so the error can explain that clearly.
    """
    return bool(load_config().token)


def _json_response(resp: Any) -> dict[str, Any]:
    raw = resp.read().decode("utf-8")
    if not raw:
        return {"ok": True}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {"ok": False, "error": "invalid_gateway_json", "raw": raw[:1000]}
    return parsed if isinstance(parsed, dict) else {"ok": True, "data": parsed}


def _call_gateway(method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = load_config()
    if not cfg.token:
        return {
            "ok": False,
            "error": "missing_token",
            "message": "Set GITMAS_MEMORY_HTTP_TOKEN / GITMAS_HTTP_TOKEN, or create ~/.gitmas/memory-server/http.token / ~/.claude/memory-server/http.token",
        }

    body = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Authorization": f"Bearer {cfg.token}"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = Request(f"{cfg.base_url}{path}", data=body, headers=headers, method=method)
    try:
        with urlopen(req, timeout=cfg.timeout) as resp:
            result = _json_response(resp)
            result.setdefault("ok", 200 <= getattr(resp, "status", 200) < 300)
            return result
    except HTTPError as exc:
        try:
            result = _json_response(exc)
        except Exception:
            result = {"ok": False, "error": exc.reason or "http_error"}
        result.setdefault("ok", False)
        result["status"] = exc.code
        return result
    except URLError as exc:
        return {"ok": False, "error": "gateway_unreachable", "message": str(exc.reason)}
    except TimeoutError:
        return {"ok": False, "error": "gateway_timeout"}


def _identity(extra: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = load_config()
    data: dict[str, Any] = {
        "agent": cfg.agent,
        "source": cfg.source,
        "user_id": cfg.user_id,
        "device_id": cfg.device_id,
    }
    if extra:
        data.update({k: v for k, v in extra.items() if v is not None and v != ""})
    return data


def _emit(result: dict[str, Any]) -> str:
    return json.dumps(result, ensure_ascii=False, indent=2)


def unified_memory_store(
    content: str,
    description: str = "",
    type: str = "project",
    project: str | None = None,
    tags: list[str] | None = None,
    scope: str = "project",
    visibility: str = "all",
) -> str:
    """Store a cross-agent memory through the local Gitmas Memory gateway."""
    payload = _identity({
        "content": content,
        "description": description or content[:120],
        "type": type,
        "project": project,
        "tags": tags or [],
        "scope": scope,
        "visibility": visibility,
    })
    return _emit(_call_gateway("POST", "/memory/store", payload))


def unified_memory_search(
    query: str,
    project: str | None = None,
    limit: int = 5,
    type: str | None = None,
    scope: str | None = None,
    min_score: float = 0.0,
    chronological: bool | None = None,
) -> str:
    """Search cross-agent memories through the local Gitmas Memory gateway."""
    payload = _identity({
        "query": query,
        "limit": limit,
        "type": type,
        "scope": scope,
        "project": project,
        "min_score": min_score,
        "chronological": chronological,
    })
    return _emit(_call_gateway("POST", "/memory/search", payload))


def unified_memory_recent(
    project: str | None = None,
    limit: int = 10,
    type: str | None = None,
    scope: str | None = None,
) -> str:
    """Return newest cross-agent memories, optionally filtered by project/type."""
    params = _identity({
        "limit": limit,
        "project": project,
        "type": type,
        "scope": scope,
    })
    query = urlencode(params)
    return _emit(_call_gateway("GET", f"/memory/recent?{query}"))


UNIFIED_MEMORY_STORE_SCHEMA = {
    "name": "unified_memory_store",
    "description": (
        "Store durable cross-agent memory in Karl's Gitmas Memory gateway. "
        "Use for project facts, handoffs, decisions, feedback, and information "
        "that Claude Code/Hermes/Codex/Pi should all be able to retrieve. This "
        "does not replace Hermes' built-in profile memory; it writes to Gitmas Memory."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "content": {"type": "string", "description": "Full memory content to store."},
            "description": {"type": "string", "description": "Short one-line summary/title."},
            "type": {"type": "string", "enum": ["project", "user", "feedback", "reference"], "default": "project"},
            "project": {"type": "string", "description": "Project key such as infra, novasouls, voice-pipeline."},
            "tags": {"type": "array", "items": {"type": "string"}},
            "scope": {"type": "string", "enum": ["global", "project", "agent", "user"], "default": "project"},
            "visibility": {"type": "string", "default": "all"},
        },
        "required": ["content"],
    },
}

UNIFIED_MEMORY_SEARCH_SCHEMA = {
    "name": "unified_memory_search",
    "description": "Search Karl's shared cross-agent Gitmas Memory gateway using natural language.",
    "parameters": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Natural language search query."},
            "project": {"type": "string", "description": "Optional project filter."},
            "limit": {"type": "integer", "default": 5},
            "type": {"type": "string", "enum": ["project", "user", "feedback", "reference"]},
            "scope": {"type": "string", "enum": ["global", "project", "agent", "user"]},
            "min_score": {"type": "number", "default": 0.0},
            "chronological": {"type": "boolean", "description": "Force newest-first behavior for time-based queries."},
        },
        "required": ["query"],
    },
}

UNIFIED_MEMORY_RECENT_SCHEMA = {
    "name": "unified_memory_recent",
    "description": "List newest Gitmas Memory entries deterministically, optionally filtered by project/type/scope.",
    "parameters": {
        "type": "object",
        "properties": {
            "project": {"type": "string", "description": "Optional project filter."},
            "limit": {"type": "integer", "default": 10},
            "type": {"type": "string", "enum": ["project", "user", "feedback", "reference"]},
            "scope": {"type": "string", "enum": ["global", "project", "agent", "user"]},
        },
    },
}

registry.register(
    name="unified_memory_store",
    toolset="unified_memory",
    schema=UNIFIED_MEMORY_STORE_SCHEMA,
    handler=lambda args, **kw: unified_memory_store(
        content=args.get("content", ""),
        description=args.get("description", ""),
        type=args.get("type", "project"),
        project=args.get("project"),
        tags=args.get("tags"),
        scope=args.get("scope", "project"),
        visibility=args.get("visibility", "all"),
    ),
    check_fn=check_requirements,
    description="Store durable cross-agent shared memory via local Gitmas Memory HTTP gateway",
    emoji="🧠",
)

registry.register(
    name="unified_memory_search",
    toolset="unified_memory",
    schema=UNIFIED_MEMORY_SEARCH_SCHEMA,
    handler=lambda args, **kw: unified_memory_search(
        query=args.get("query", ""),
        project=args.get("project"),
        limit=args.get("limit", 5),
        type=args.get("type"),
        scope=args.get("scope"),
        min_score=args.get("min_score", 0.0),
        chronological=args.get("chronological"),
    ),
    check_fn=check_requirements,
    description="Search durable cross-agent shared memory via local Gitmas Memory HTTP gateway",
    emoji="🧠",
)

registry.register(
    name="unified_memory_recent",
    toolset="unified_memory",
    schema=UNIFIED_MEMORY_RECENT_SCHEMA,
    handler=lambda args, **kw: unified_memory_recent(
        project=args.get("project"),
        limit=args.get("limit", 10),
        type=args.get("type"),
        scope=args.get("scope"),
    ),
    check_fn=check_requirements,
    description="List recent durable cross-agent memories via local Gitmas Memory HTTP gateway",
    emoji="🧠",
)
