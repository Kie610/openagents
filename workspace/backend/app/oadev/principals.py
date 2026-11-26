"""Machine principals: issue, list, rotate, revoke (OAdev fork, prototype 12).

    POST   /v1/oadev/principals {network, name, scopes?, agents?, note?}   signed-in workspace admin
    GET    /v1/oadev/principals?network=                                  admin / bit (read)
    POST   /v1/oadev/principals/{pid}/rotate {network}                     signed-in workspace admin
    DELETE /v1/oadev/principals/{pid}?network=                            signed-in workspace admin

Presets (principal_gate.PRESETS): bit-ops, collector, reminders, skills-push;
another name needs explicit scopes. The plain token is returned only by issue
and rotate. Only people manage principals: a principal token can never reach
these routes (ALWAYS_DENIED at the edge), and an agent — bit included — gets 403
here, so bit-ops cannot widen itself (§10-6).
"""

import re
import secrets
from typing import List, Optional

from fastapi import Depends, Header, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access import role_at_least
from app.database import get_db
from app.oadev import audit
from app.oadev import workitems as wi
from app.oadev.docs import _shared_manager
from app.oadev.models import OadevMachinePrincipal as P, _now
from app.oadev.principal_gate import PRESETS, TOKEN_PREFIX, forget_cached_tokens, hash_token, shared_token_uses
from app.oadev.projects_router import _is_uuid, _load_view, router
from app.response import ResponseCode, json_response, success_response

_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
_RULE = re.compile(r"^(\*|GET|POST|PUT|PATCH|DELETE) /v1/[A-Za-z0-9_\-/{}*.]*$")
_AGENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,79}$")


class PrincipalBody(BaseModel):
    network: str
    name: Optional[str] = None
    scopes: Optional[List[str]] = None
    agents: Optional[List[str]] = None
    note: Optional[str] = None


class NetworkBody(BaseModel):
    network: str


def _admin_person(ctx) -> bool:
    return wi.is_person(ctx) and role_at_least(ctx.role, "admin")


def _out(p: P) -> dict:
    iso = lambda d: d.isoformat() if d else None  # noqa: E731
    return {"id": p.id, "name": p.name, "token_prefix": p.token_prefix, "scopes": p.scopes or [], "agents": p.agents or [],
            "status": p.status, "note": p.note, "created_by": p.created_by, "created_at": iso(p.created_at),
            "rotated_at": iso(p.rotated_at), "revoked_at": iso(p.revoked_at), "revoked_by": p.revoked_by,
            "last_used_at": iso(p.last_used_at)}


def _new_token():
    raw = TOKEN_PREFIX + secrets.token_urlsafe(32)
    return raw, hash_token(raw), raw[:len(TOKEN_PREFIX) + 6]


def _load(db, network, token, authorization, pid=None):
    ctx, err = _load_view(db, network, token, authorization)
    if err:
        return None, None, err
    if not _admin_person(ctx):
        return None, None, json_response(ResponseCode.FORBIDDEN, "Only a signed-in workspace admin manages machine credentials")
    if pid is None:
        return ctx, None, None
    p = db.get(P, pid) if _is_uuid(pid) else None
    if p is None or str(p.workspace_id) != ctx.wid:
        return None, None, json_response(ResponseCode.NOT_FOUND, "Machine credential not found")
    return ctx, p, None


@router.post("/oadev/principals")
def issue_principal(body: PrincipalBody, db: Session = Depends(get_db),
                    x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, _, err = _load(db, body.network, x_workspace_token, authorization)
    if err:
        return err
    name = (body.name or "").strip().lower()
    if not _NAME.match(name):
        return json_response(ResponseCode.BAD_REQUEST, "name: lowercase letters, digits and '-'")
    preset = PRESETS.get(name, {})
    scopes = [s.strip() for s in (body.scopes if body.scopes is not None else preset.get("scopes", []))]
    agents = [a.strip() for a in (body.agents if body.agents is not None else preset.get("agents", []))]
    if not scopes:
        return json_response(ResponseCode.BAD_REQUEST, f"scopes are required for a name other than {', '.join(PRESETS)}")
    bad = [s for s in scopes if not _RULE.match(s)] + [a for a in agents if not _AGENT.match(a)]
    if bad or len(scopes) > 20 or len(agents) > 10:
        return json_response(ResponseCode.BAD_REQUEST, f"bad scope or agent: {', '.join(bad[:3]) or 'too many'}")
    raw, digest, prefix = _new_token()
    actor = ctx.viewer.label
    p = db.execute(select(P).where(P.workspace_id == ctx.workspace.id, P.name == name)).scalar_one_or_none()
    if p is not None and p.status == "active":
        return json_response(ResponseCode.CONFLICT, "An active credential with this name exists; rotate or revoke it")
    if p is None:
        p = P(workspace_id=ctx.workspace.id, name=name, token_hash=digest, token_prefix=prefix, scopes=scopes, agents=agents,
              status="active", note=wi.clean_note(body.note), created_by=actor)
        db.add(p)
    else:   # re-issue a revoked name: same row, new token
        p.token_hash, p.token_prefix, p.scopes, p.agents = digest, prefix, scopes, agents
        p.status, p.revoked_at, p.revoked_by, p.rotated_at = "active", None, None, _now()
        p.note = wi.clean_note(body.note) or p.note
    db.flush()
    audit.record(db, ctx, "principal.issue", "machine_principal", p.id,
                 diff=audit.created({"name": name, "scopes": scopes, "agents": agents, "token_prefix": prefix}))
    db.commit()
    return success_response({"principal": _out(p), "token": raw,
                             "note": "This is the only time the token is shown. Store it where the caller reads it."})


@router.get("/oadev/principals")
def list_principals(network: str = Query(...), db: Session = Depends(get_db),
                    x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, err = _load_view(db, network, x_workspace_token, authorization)
    if err:
        return err
    if not (_admin_person(ctx) or _shared_manager(ctx)):
        return json_response(ResponseCode.FORBIDDEN, "Only a workspace admin (or bit) reads machine credentials")
    rows = db.execute(select(P).where(P.workspace_id == ctx.workspace.id).order_by(P.name)).scalars().all()
    return success_response({"principals": [_out(p) for p in rows], "presets": PRESETS,
                             "shared_token_uses": shared_token_uses(ctx.workspace.password_hash)})


@router.post("/oadev/principals/{pid}/rotate")
def rotate_principal(pid: str, body: NetworkBody, db: Session = Depends(get_db),
                     x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, p, err = _load(db, body.network, x_workspace_token, authorization, pid)
    if err:
        return err
    if p.status != "active":
        return json_response(ResponseCode.CONFLICT, "Revoked; issue it again instead")
    raw, digest, prefix = _new_token()
    old = p.token_prefix
    p.token_hash, p.token_prefix, p.rotated_at = digest, prefix, _now()
    audit.record(db, ctx, "principal.rotate", "machine_principal", p.id, diff={"token_prefix": [old, prefix]})
    db.commit()
    forget_cached_tokens()
    return success_response({"principal": _out(p), "token": raw})


@router.delete("/oadev/principals/{pid}")
def revoke_principal(pid: str, network: str = Query(...), db: Session = Depends(get_db),
                     x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, p, err = _load(db, network, x_workspace_token, authorization, pid)
    if err:
        return err
    if p.status != "active":
        return json_response(ResponseCode.CONFLICT, "Already revoked")
    p.status, p.revoked_at, p.revoked_by = "revoked", _now(), ctx.viewer.label
    audit.record(db, ctx, "principal.revoke", "machine_principal", p.id, diff={"status": ["active", "revoked"]})
    db.commit()
    forget_cached_tokens()
    return success_response({"principal": _out(p)})
