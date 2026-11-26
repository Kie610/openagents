"""The request edge for machine principals and the login allow-list (OAdev fork, prototype 12).

OadevPrincipalMiddleware (pure ASGI, registered in app/main.py):

* `X-Workspace-Token: oap_…` — a machine principal (oadev_machine_principals).
  The request must match the principal's scopes ("METHOD /path-prefix", "*"
  for any method, "*" inside a path for one segment) and must not hit
  ALWAYS_DENIED (principal management, rotate-token). An agent name it claims
  (X-Agent-Name, or source=openagents:<name>) must be one the principal may
  use. Accepted → the header is replaced by the workspace's current token and
  the principal's name is kept in a ContextVar (audit actor). Rejected → 403;
  revoked or unknown oap_ tokens → 401. Nothing upstream compares differently.
* Any other token passes untouched (per-node tokens, the shared token). Uses of
  the shared token are counted per agent name for the migration inventory
  (shared_token_uses). With OADEV_PRINCIPAL_REQUIRED_AGENTS (e.g. "bit") those
  agent names may no longer be claimed with the shared token — switched on when
  the migration is done (design memo §10-6, together with rotate-token).
* `Authorization: Bearer` with OADEV_ALLOWED_LOGIN_EMAILS set: a verified
  person whose email is not listed gets 401 (§12-4). Unset = no restriction.
"""

import fnmatch
import hashlib
import json
import logging
import os
import threading
import time
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Optional

logger = logging.getLogger(__name__)

TOKEN_PREFIX = "oap_"
ALWAYS_DENIED = ("* /v1/oadev/principals", "POST /v1/workspaces/*/rotate-token")
PRESETS = {
    "bit-ops": {"agents": ["bit"], "scopes": ["* /v1/"]},
    "collector": {"agents": [], "scopes": ["POST /v1/oadev/usage"]},
    "reminders": {"agents": [], "scopes": ["POST /v1/oadev/reminders/run"]},
    "skills-push": {"agents": ["bit"], "scopes": ["POST /v1/oadev/skills/sync"]},
}
_LAST_USED_EVERY = 300
_CACHE_TTL = 300

current_principal: ContextVar[Optional[str]] = ContextVar("oadev_principal", default=None)

_lock = threading.Lock()
_kind_cache = {}          # sha256(token) -> (expires, kind, workspace_id)
_shared_uses = {}         # (workspace_id, agent or "-") -> {"count", "last_seen"}


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def scope_matches(rule: str, method: str, path: str) -> bool:
    m, _, pattern = rule.strip().partition(" ")
    if m not in ("*", method.upper()):
        return False
    pattern = pattern.strip()
    if "*" in pattern:
        return fnmatch.fnmatchcase(path, pattern) or fnmatch.fnmatchcase(path, pattern.rstrip("/") + "/*")
    return path == pattern.rstrip("/") or path.startswith(pattern if pattern.endswith("/") else pattern + "/") \
        or path == pattern


def allowed(scopes, method: str, path: str) -> bool:
    if any(scope_matches(r, method, path) for r in ALWAYS_DENIED):
        return False
    return any(scope_matches(r, method, path) for r in scopes or [])


def shared_token_uses(workspace_token: Optional[str]) -> list:
    """Uses of this workspace's current shared token seen by this process (no DB on the request path:
    the edge keeps a short hash of every non-principal token, matched here)."""
    if not workspace_token:
        return []
    mine = hash_token(workspace_token)[:16]
    with _lock:
        return [{"agent": a if a != "-" else None, **v} for (h, a), v in sorted(_shared_uses.items()) if h == mine]


def _env_set(name: str) -> set:
    return {x.strip().lower() for x in os.environ.get(name, "").split(",") if x.strip()}


def _token_kind(db, token: str):
    """('shared', workspace_id) | ('node', workspace_id) | (None, None) — cached briefly."""
    key = hash_token(token)
    now = time.time()
    with _lock:
        hit = _kind_cache.get(key)
        if hit and hit[0] > now:
            return hit[1], hit[2]
    from sqlalchemy import select
    from app.models import Node, Workspace
    kind, wid = None, None
    ws = db.execute(select(Workspace.id).where(Workspace.password_hash == token)).first()
    if ws:
        kind, wid = "shared", str(ws[0])
    else:
        node = db.execute(select(Node.workspace_id).where(Node.token == token)).first()
        if node:
            kind, wid = "node", str(node[0])
    with _lock:
        if len(_kind_cache) > 5000:
            _kind_cache.clear()
        _kind_cache[key] = (now + _CACHE_TTL, kind, wid)
    return kind, wid


def forget_cached_tokens() -> None:
    with _lock:
        _kind_cache.clear()


def _note_use(token: str, agent: Optional[str]) -> None:
    key = (hash_token(token)[:16], (agent or "-").lower())
    with _lock:
        if key not in _shared_uses and len(_shared_uses) > 2000:
            return
        rec = _shared_uses.setdefault(key, {"count": 0, "last_seen": None})
        rec["count"] += 1
        rec["last_seen"] = datetime.now(timezone.utc).isoformat()


def _decide(method: str, path: str, token: Optional[str], authorization: Optional[str], agent: Optional[str]):
    """→ (status, message, new_token, principal_name). status None = let it through.
    The hot path (polling with a shared or per-node token) touches no database."""
    if token and not token.startswith(TOKEN_PREFIX):
        _note_use(token, agent)
        if not (agent and agent.lower() in _env_set("OADEV_PRINCIPAL_REQUIRED_AGENTS")):
            token_checked = True
        else:
            token_checked = False
    else:
        token_checked = True
    allow = _env_set("OADEV_ALLOWED_LOGIN_EMAILS")
    needs_login_check = bool(allow and authorization and authorization.lower().startswith("bearer "))
    if token_checked and not needs_login_check and not (token and token.startswith(TOKEN_PREFIX)):
        return None, None, None, None
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        if token and token.startswith(TOKEN_PREFIX):
            from sqlalchemy import select
            from app.models import Workspace
            from app.oadev.models import OadevMachinePrincipal as P
            p = db.execute(select(P).where(P.token_hash == hash_token(token))).scalar_one_or_none()
            if p is None or p.status != "active":
                return 401, "This machine credential is unknown or revoked", None, None
            ws = db.get(Workspace, p.workspace_id)
            if ws is None or ws.status == "deleted" or not ws.password_hash:
                return 401, "The workspace of this machine credential is not available", None, None
            if not allowed(p.scopes, method, path):
                return 403, f"The machine credential '{p.name}' may not {method} {path}", None, None
            if agent and agent.lower() not in {a.lower() for a in (p.agents or [])}:
                return 403, f"The machine credential '{p.name}' may not act as {agent}", None, None
            now = datetime.now(timezone.utc)
            last = p.last_used_at
            if last is None or (now - (last if last.tzinfo else last.replace(tzinfo=timezone.utc))).total_seconds() > _LAST_USED_EVERY:
                p.last_used_at = now
                db.commit()
            return None, None, ws.password_hash, p.name
        if not token_checked:
            kind, _ = _token_kind(db, token)
            if kind == "shared":
                return 403, f"Acting as {agent} needs its machine credential (the shared token is not enough)", None, None
        if needs_login_check:
            from app import access
            bearer = authorization[7:].strip()
            if bearer and not access.repeats_machine_token(token, authorization):
                claims = access.verify_identity_claims(bearer)
                email = ((claims or {}).get("email") or "").strip().lower()
                if email and email not in allow:
                    return 401, "This account is not allowed to sign in here", None, None
        return None, None, None, None
    finally:
        db.close()


class OadevPrincipalMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = scope.get("headers") or []
        token = authorization = None
        hdict = {}
        for k, v in headers:
            key = k.decode("latin-1").lower()
            val = v.decode("latin-1")
            hdict[key] = val
            if key == "x-workspace-token":
                token = val
            elif key == "authorization":
                authorization = val
        if not token and not authorization:
            return await self.app(scope, receive, send)
        from urllib.parse import parse_qs
        from app.services.access_model import agent_name_from_request
        query = {}
        raw = scope.get("query_string") or b""
        if b"source=" in raw:
            try:
                query = {k: v[0] for k, v in parse_qs(raw.decode("utf-8", errors="replace")).items() if v}
            except Exception:  # noqa: BLE001
                query = {}
        agent = agent_name_from_request(hdict, query)
        import anyio
        try:
            status, message, new_token, name = await anyio.to_thread.run_sync(
                _decide, scope.get("method", "GET"), scope.get("path", ""), token, authorization, agent)
        except Exception:  # noqa: BLE001 — never turn an internal error into an open door or an outage
            logger.warning("oadev principal gate: check failed", exc_info=True)
            if token and token.startswith(TOKEN_PREFIX):
                status, message, new_token, name = 503, "Machine credential check is unavailable", None, None
            else:
                status, message, new_token, name = None, None, None, None
        if status is not None:
            body = json.dumps({"code": status, "message": message, "data": None}).encode("utf-8")
            await send({"type": "http.response.start", "status": status,
                        "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
            await send({"type": "http.response.body", "body": body})
            return
        if new_token is not None:
            scope = dict(scope)
            scope["headers"] = [(k, new_token.encode("latin-1")) if k.decode("latin-1").lower() == "x-workspace-token" else (k, v)
                                for k, v in headers]
        mark = current_principal.set(name)
        try:
            return await self.app(scope, receive, send)
        finally:
            current_principal.reset(mark)
