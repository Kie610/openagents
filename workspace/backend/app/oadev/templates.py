"""Templates: project templates and decomposition templates (OAdev fork, prototype 10).

    POST   /v1/oadev/templates {network, kind, name, description?, body}           admin / bit
    GET    /v1/oadev/templates?network=&kind=&include_archived=
    GET    /v1/oadev/templates/{tid}?network=
    PUT    /v1/oadev/templates/{tid} {network, expected_version, name?, description?, body?}   admin / bit
    DELETE /v1/oadev/templates/{tid}?network=                                       archive, admin / bit
    POST   /v1/oadev/templates/{tid}/expand {network, name, key?, code_location?, bindings, start?, note?}
    POST   /v1/oadev/template-expansions/{xid}/start {network}                      owner action
    POST   /v1/projects/{id}/tasks/{task_id}/decompose/from-template {network, template_id, overrides?,
                                                                      confirmation?, final_check?, note?,
                                                                      supersede?, adopt?, cancel?}

Templates belong to the workspace (decision ①) and live in one table with
kind project | decomposition (Q1). Changing them: signed-in workspace admin
or bit; versions move with expected_version (conditional UPDATE).

Project template body — people are written as roles, bound at expansion (②):

    roles:        [{key, kind: agent|human, default?}]
    members:      [{role, project_role: owner|member}]
    assignments:  [{phase, role}]                       prototype 2
    tasks:        [{key, title, role, phase?, note?, channel?}]   prototype 4
    docs:         [{mode: reference|copy, doc, pinned_version?}]  prototype 5
    channels:     [{name ("{key}" allowed), create?, brief?, title?}]
    workflows:    [{name, description?, steps, max_returns?}]     prototype 7 (definitions only)
    decompositions: [decomposition template ids]              referenced, applied later
    start:        true | false

Expansion (Q2: into a new project only) checks every role, doc and channel
first — a role nobody is bound to is 400 and nothing is created — then
creates everything in one transaction and keeps, in the expansion record,
the body as used (roles resolved), the bindings and the ids it created
(the prototype-7 snapshot pattern). Channels to create are created through
upstream's channel event just before that transaction. Assignments and
initial tasks: with start=false they are not created until an owner starts
the expansion; notices are batched, one per assignee (⑥).

Decomposition template body:

    items: [{key, title, requirement?, phase?, note?, input_doc?, input_doc_version?,
             assignee: "self" | {"phase": p} | {"role": r} | {"member": name-or-email}}]
    confirmation?, final_check?, max_returns?, note?

Applying it builds the same request as POST .../decompose and goes through
decomposition.create_plan() (④), so the Q2 raise and the §10 final check
apply exactly as for a hand-written plan; the template can only ask for
more, never less.
"""

import re
from typing import Dict, List, Optional

from fastapi import Depends, Header, Query
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.access import role_at_least
from app.database import get_db
from app.models import Channel, Workspace
from app.oadev import audit
from app.oadev import workitems as wi
from app.oadev.delivery import deliver
from app.oadev.docs import _find_doc, _shared_manager, new_doc
from app.oadev.models import (
    DOC_KINDS, PHASES, DocReference, DocVersion, OadevTemplate as Tmpl, OadevTemplateExpansion as Exp,
    OadevWorkflowDefinition, Project, ProjectAssignment, ProjectChannel, ProjectMember, ProjectTask, _now,
)
from app.oadev.projects_router import (
    _agent_in_workspace, _channel_by_name, _is_uuid, _load_project, _load_view, _resolve_human, _visible_channel,
    router,
)
from app.response import ResponseCode, json_response, success_response

_KEY = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
_PKEY = re.compile(r"^[a-z0-9][a-z0-9-]{0,30}$")
MAX_ELEMENTS = 50


class TemplateBody(BaseModel):
    network: str
    kind: Optional[str] = None
    name: Optional[str] = None
    description: Optional[str] = None
    body: Optional[dict] = None
    expected_version: Optional[int] = None


class ExpandBody(BaseModel):
    network: str
    name: str
    key: Optional[str] = None
    code_location: Optional[str] = None
    bindings: Optional[Dict[str, str]] = None
    start: Optional[bool] = None
    note: Optional[str] = None


class StartBody(BaseModel):
    network: str


class FromTemplateBody(BaseModel):
    network: str
    template_id: str
    overrides: Optional[Dict[str, dict]] = None
    confirmation: Optional[str] = None
    final_check: Optional[str] = None
    note: Optional[str] = None
    supersede: bool = False
    adopt: Optional[List[str]] = None
    cancel: Optional[List[str]] = None


# ---------------------------------------------------------------------------
# Body validation (shape only; references are checked again at use)
# ---------------------------------------------------------------------------

def _err(msg):
    return None, msg


def _check_project_body(db, ctx, body: dict):
    if not isinstance(body, dict):
        return _err("body must be an object")
    roles = body.get("roles") or []
    keys = set()
    for r in roles:
        if not isinstance(r, dict) or not _KEY.match(str(r.get("key", ""))) or r["key"] in keys:
            return _err("roles: unique keys (lowercase letters, digits, '_' or '-')")
        if r.get("kind") not in ("agent", "human"):
            return _err(f"role {r['key']}: kind must be agent or human")
        keys.add(r["key"])

    def role_ok(x):
        return isinstance(x, dict) and x.get("role") in keys
    for part in ("members", "assignments", "tasks", "docs", "channels", "workflows", "decompositions"):
        v = body.get(part) or []
        if not isinstance(v, list) or len(v) > MAX_ELEMENTS:
            return _err(f"{part}: a list of at most {MAX_ELEMENTS}")
    for m in body.get("members") or []:
        if not role_ok(m) or m.get("project_role", "member") not in ("owner", "member"):
            return _err("members: {role, project_role: owner|member}")
    phases = set()
    for a in body.get("assignments") or []:
        if not role_ok(a) or a.get("phase") not in PHASES or a["phase"] in phases:
            return _err(f"assignments: {{phase, role}}, one per phase ({', '.join(PHASES)})")
        phases.add(a["phase"])
    tkeys = set()
    for t in body.get("tasks") or []:
        if not role_ok(t) or not _KEY.match(str(t.get("key", ""))) or t["key"] in tkeys or not str(t.get("title", "")).strip():
            return _err("tasks: {key, title, role, phase?, note?, channel?}")
        if t.get("phase") and t["phase"] not in PHASES:
            return _err(f"task {t['key']}: unknown phase")
        tkeys.add(t["key"])
    for d in body.get("docs") or []:
        if not isinstance(d, dict) or d.get("mode") not in ("reference", "copy") or not d.get("doc"):
            return _err("docs: {mode: reference|copy, doc, pinned_version?}")
    briefs = 0
    for c in body.get("channels") or []:
        if not isinstance(c, dict) or not str(c.get("name", "")).strip():
            return _err("channels: {name, create?, brief?, title?}")
        briefs += 1 if c.get("brief") else 0
    if briefs > 1:
        return _err("channels: at most one brief channel")
    from app.oadev.workflows import StepSpec, _clean_steps
    for w in body.get("workflows") or []:
        if not isinstance(w, dict) or not str(w.get("name", "")).strip():
            return _err("workflows: {name, steps, ...}")
        try:
            _, problem = _clean_steps([StepSpec(**s) for s in w.get("steps") or []])
        except Exception:  # noqa: BLE001 — malformed step
            problem = "malformed step"
        if problem:
            return _err(f"workflow {w['name']}: {problem}")
    for tid in body.get("decompositions") or []:
        t = db.get(Tmpl, tid) if _is_uuid(tid) else None
        if t is None or str(t.workspace_id) != ctx.wid or t.kind != "decomposition":
            return _err("decompositions: ids of decomposition templates of this workspace")
    if "start" in body and not isinstance(body["start"], bool):
        return _err("start must be true or false")
    return body, None


def _check_decomposition_body(body: dict):
    if not isinstance(body, dict):
        return _err("body must be an object")
    items = body.get("items") or []
    if not items or len(items) > 20:
        return _err("items: 1 to 20")
    keys = set()
    for i in items:
        if not isinstance(i, dict) or not _KEY.match(str(i.get("key", ""))) or i["key"] in keys \
                or not str(i.get("title", "")).strip():
            return _err("items: unique keys and a title each")
        a = i.get("assignee")
        if not (a == "self" or (isinstance(a, dict) and len(a) == 1 and next(iter(a)) in ("phase", "role", "member"))):
            return _err(f"item {i['key']}: assignee is \"self\", {{phase}}, {{role}} or {{member}}")
        if isinstance(a, dict) and "phase" in a and a["phase"] not in PHASES:
            return _err(f"item {i['key']}: unknown phase")
        keys.add(i["key"])
    if body.get("confirmation") not in (None, "none", "agent", "person"):
        return _err("confirmation must be none, agent or person")
    if body.get("final_check") not in (None, "none", "agent", "person"):
        return _err("final_check must be none, agent or person")
    return body, None


def _check_body(db, ctx, kind, body):
    return _check_project_body(db, ctx, body) if kind == "project" else _check_decomposition_body(body)


def _out(t: Tmpl) -> dict:
    return {"id": t.id, "kind": t.kind, "name": t.name, "description": t.description, "body": t.body,
            "version": t.version, "status": t.status, "created_by": t.created_by, "created_at": wi.iso(t.created_at),
            "updated_by": t.updated_by, "updated_at": wi.iso(t.updated_at)}


def _load_tmpl(db, network, token, authorization, tid, *, manage=False):
    ctx, err = _load_view(db, network, token, authorization)
    if err:
        return None, None, err
    t = db.get(Tmpl, tid) if _is_uuid(tid) else None
    if t is None or str(t.workspace_id) != ctx.wid:
        return None, None, json_response(ResponseCode.NOT_FOUND, "Template not found")
    if manage and not _shared_manager(ctx):
        return None, None, json_response(ResponseCode.FORBIDDEN, "Only a signed-in workspace admin (or bit) changes templates")
    return ctx, t, None


def _trec(db, ctx, action, kind, tid, *, project_id=None, diff=None, reason=None):
    audit.record(db, ctx, action, kind, tid, project_id=project_id, diff=diff, reason=reason)


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------

@router.post("/oadev/templates")
def create_template(body: TemplateBody, db: Session = Depends(get_db),
                    x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, err = _load_view(db, body.network, x_workspace_token, authorization)
    if err:
        return err
    if not _shared_manager(ctx):
        return json_response(ResponseCode.FORBIDDEN, "Only a signed-in workspace admin (or bit) creates templates")
    if body.kind not in ("project", "decomposition"):
        return json_response(ResponseCode.BAD_REQUEST, "kind must be project or decomposition")
    name = (body.name or "").strip()[:120]
    if not name:
        return json_response(ResponseCode.BAD_REQUEST, "name is required")
    checked, problem = _check_body(db, ctx, body.kind, body.body)
    if problem:
        return json_response(ResponseCode.BAD_REQUEST, problem)
    t = Tmpl(workspace_id=ctx.workspace.id, kind=body.kind, name=name, description=wi.clean_note(body.description),
             body=checked, version=1, created_by=ctx.viewer.label, updated_by=ctx.viewer.label)
    db.add(t)
    db.flush()
    _trec(db, ctx, "template.create", "template", t.id, diff=audit.created({"kind": t.kind, "name": name, "version": 1}))
    db.commit()
    return success_response({"template": _out(t)})


@router.get("/oadev/templates")
def list_templates(network: str = Query(...), kind: Optional[str] = Query(None),
                   include_archived: Optional[str] = Query(None), db: Session = Depends(get_db),
                   x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, err = _load_view(db, network, x_workspace_token, authorization)
    if err:
        return err
    q = select(Tmpl).where(Tmpl.workspace_id == ctx.workspace.id)
    if kind:
        q = q.where(Tmpl.kind == kind)
    if str(include_archived).lower() not in ("1", "true"):
        q = q.where(Tmpl.status == "active")
    # U7: can_manage = the rule the write routes use (signed-in workspace admin or bit); the settings screens read it
    return success_response({"templates": [_out(t) for t in db.execute(q.order_by(Tmpl.kind, Tmpl.name)).scalars()],
                             "can_manage": _shared_manager(ctx)})


@router.get("/oadev/templates/{tid}")
def get_template(tid: str, network: str = Query(...), db: Session = Depends(get_db),
                 x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, t, err = _load_tmpl(db, network, x_workspace_token, authorization, tid)
    if err:
        return err
    exps = db.execute(select(Exp).where(Exp.template_id == t.id).order_by(Exp.expanded_at.desc()).limit(50)).scalars().all()
    return success_response({"template": _out(t), "expansions": [
        {"id": x.id, "project_id": x.project_id, "template_version": x.template_version, "started": bool(x.started),
         "expanded_by": x.expanded_by, "expanded_at": wi.iso(x.expanded_at)} for x in exps], "can_manage": _shared_manager(ctx)})


@router.put("/oadev/templates/{tid}")
def update_template(tid: str, body: TemplateBody, db: Session = Depends(get_db),
                    x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, t, err = _load_tmpl(db, body.network, x_workspace_token, authorization, tid, manage=True)
    if err:
        return err
    if t.status != "active":
        return json_response(ResponseCode.CONFLICT, "This template is archived")
    if body.expected_version is None:
        return json_response(ResponseCode.BAD_REQUEST, "expected_version is required")
    if body.expected_version != t.version:
        return json_response(ResponseCode.CONFLICT, f"expected_version is stale; current is {t.version}",
                             data={"version": t.version})
    values = {}
    if body.name is not None:
        values["name"] = body.name.strip()[:120] or t.name
    if "description" in body.model_fields_set:
        values["description"] = wi.clean_note(body.description)
    if body.body is not None:
        checked, problem = _check_body(db, ctx, t.kind, body.body)
        if problem:
            return json_response(ResponseCode.BAD_REQUEST, problem)
        values["body"] = checked
    diff = audit.changes({k: getattr(t, k) for k in values if k != "body"}, {k: v for k, v in values.items() if k != "body"})
    if "body" in values and values["body"] != t.body:
        diff["body"] = ["(previous)", "(changed)"]
    if not diff:
        return success_response({"template": _out(t), "changed": False})
    diff["version"] = [t.version, t.version + 1]
    res = db.execute(update(Tmpl).where(Tmpl.id == t.id, Tmpl.version == t.version)
                     .values(**values, version=t.version + 1, updated_by=ctx.viewer.label, updated_at=_now())
                     .execution_options(synchronize_session=False))
    if res.rowcount != 1:
        db.rollback()
        return json_response(ResponseCode.CONFLICT, "The template changed meanwhile; reload and retry")
    _trec(db, ctx, "template.update", "template", t.id, diff=diff)
    db.commit()
    db.refresh(t)
    return success_response({"template": _out(t), "changed": True})


@router.delete("/oadev/templates/{tid}")
def archive_template(tid: str, network: str = Query(...), db: Session = Depends(get_db),
                     x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, t, err = _load_tmpl(db, network, x_workspace_token, authorization, tid, manage=True)
    if err:
        return err
    if t.status != "archived":
        _trec(db, ctx, "template.archive", "template", t.id, diff={"status": [t.status, "archived"]})
        t.status, t.updated_by, t.updated_at = "archived", ctx.viewer.label, _now()
        db.commit()
    return success_response({"template": _out(t)})


# ---------------------------------------------------------------------------
# Expansion
# ---------------------------------------------------------------------------

def _may_expand(ctx) -> bool:
    v = ctx.viewer
    if v.is_agent:
        return v.agent_name in wi.proxy_agents()
    return wi.is_person(ctx) and role_at_least(ctx.role, "member")


def _fill(text: str, key: Optional[str]) -> str:
    return text.replace("{key}", key or "")


def _work(db, ctx, project: Project, snap: dict, roles: dict, channels: dict, created: dict):
    """Assignments and initial tasks (prototype 2 / 4 rows). → {member_id: [lines]} for the batched notice."""
    from app.oadev.tasks import _label_for
    lines = {}
    now = _now()
    for a in snap.get("assignments") or []:
        mid = roles[a["role"]]["member_id"]
        row = ProjectAssignment(project_id=project.id, phase=a["phase"], member_id=mid, status="requested",
                                requested_by=ctx.viewer.label)
        db.add(row)
        db.flush()
        created.setdefault("assignments", []).append(row.id)
        _trec(db, ctx, "assignment.create", "assignment", row.id, project_id=project.id,
              diff=audit.created({"phase": a["phase"], "member_id": mid, "status": "requested", "from_template": True}))
        lines.setdefault(mid, []).append(f"工程「{wi.phase_label(a['phase'])}」の担当（POST /v1/projects/{project.id}/assignments/{row.id}/accept）")
    for t in snap.get("tasks") or []:
        mid = roles[t["role"]]["member_id"]
        member = db.get(ProjectMember, mid)
        own = wi.caller_is(db, ctx, member)
        row = ProjectTask(project_id=project.id, title=str(t["title"]).strip()[:200], phase=t.get("phase"),
                          note=wi.clean_note(t.get("note")), member_id=mid, assignee_label=_label_for(db, member),
                          channel_id=channels.get(t.get("channel")) if t.get("channel") else None,
                          created_by=ctx.viewer.label, requested_by=ctx.viewer.label,
                          status="accepted" if own else "requested",
                          responded_at=now if own else None, responded_by=ctx.viewer.label if own else None)
        db.add(row)
        db.flush()
        created.setdefault("tasks", []).append(row.id)
        _trec(db, ctx, "task.create", "task", row.id, project_id=project.id,
              diff=audit.created({"title": row.title, "member_id": mid, "status": row.status, "from_template": True}))
        if not own:
            lines.setdefault(mid, []).append(f"タスク「{row.title}」（POST /v1/projects/{project.id}/tasks/{row.id}/accept）")
    return lines


def _notify(db, project: Project, lines: dict):
    """One notice per assignee (⑥)."""
    ws = db.get(Workspace, project.workspace_id)
    for mid, items in lines.items():
        m = db.get(ProjectMember, mid)
        if m is None or not items:
            continue
        text = (f"プロジェクト「{project.name}」が雛形から立ち上がり、次の担当を依頼しました。"
                "それぞれ受諾か辞退で返事をしてください。\n" + "\n".join(f"- {x}" for x in items))
        if m.member_kind == "agent":
            text += (f"\n共通のヘッダー: -H \"X-Workspace-Token: $TOKEN\" -H \"X-Agent-Name: {m.agent_name}\"、"
                     f"本文: {{\"network\":\"{project.workspace_id}\"}}")
        deliver(db, ws, project, [m], text, title=f"{project.name}: 立ち上げの依頼",
                meta={"kind": "template_start", "project_id": project.id, "items": len(items)})


@router.post("/oadev/templates/{tid}/expand")
def expand(tid: str, body: ExpandBody, db: Session = Depends(get_db),
           x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, t, err = _load_tmpl(db, body.network, x_workspace_token, authorization, tid)
    if err:
        return err
    if t.kind != "project" or t.status != "active":
        return json_response(ResponseCode.CONFLICT, "Only an active project template can be expanded")
    if not _may_expand(ctx):
        return json_response(ResponseCode.FORBIDDEN, "Expanding a template needs a signed-in member or bit")
    tb, problem = _check_project_body(db, ctx, t.body)
    if problem:
        return json_response(ResponseCode.CONFLICT, f"The template no longer validates: {problem}")
    name = (body.name or "").strip()[:120]
    if not name:
        return json_response(ResponseCode.BAD_REQUEST, "name is required")
    if db.execute(select(Project.id).where(Project.workspace_id == ctx.workspace.id, Project.name == name)).first():
        return json_response(ResponseCode.CONFLICT, "A project with this name already exists")
    uses_key = any("{key}" in str(c.get("name", "")) for c in tb.get("channels") or [])
    if uses_key and not _PKEY.match(body.key or ""):
        return json_response(ResponseCode.BAD_REQUEST, "key is required (lowercase letters, digits, '-') for channel names")

    # --- resolve everything first; nothing is written if any of it fails ---
    bindings = dict(body.bindings or {})
    roles, missing = {}, []
    for r in tb.get("roles") or []:
        ref = (bindings.get(r["key"]) or r.get("default") or "").strip()
        if not ref:
            missing.append(r["key"])
            continue
        if r["kind"] == "agent":
            if not _agent_in_workspace(db, ctx, ref):
                db.rollback()
                return json_response(ResponseCode.BAD_REQUEST, f"role {r['key']}: {ref} is not an agent of this workspace")
            roles[r["key"]] = {"kind": "agent", "ref": ref}
        else:
            user = _resolve_human(db, ctx, ref)
            if user is None:
                db.rollback()
                return json_response(ResponseCode.BAD_REQUEST, f"role {r['key']}: {ref} is not a member of this workspace")
            roles[r["key"]] = {"kind": "human", "ref": user.email, "user_id": user.id}
    if missing:
        db.rollback()
        return json_response(ResponseCode.BAD_REQUEST, f"no one is bound to the role(s): {', '.join(missing)}")
    docs = []
    for d in tb.get("docs") or []:
        doc = _find_doc(db, ctx, d["doc"])
        if doc is None or doc.status != "active":
            db.rollback()
            return json_response(ResponseCode.BAD_REQUEST, f"doc {d['doc']} is missing or archived")
        pv = d.get("pinned_version")
        if pv is not None and not (1 <= int(pv) <= doc.current_version):
            db.rollback()
            return json_response(ResponseCode.BAD_REQUEST, f"doc {d['doc']}: pinned_version out of range")
        docs.append((d, doc))
    chans = []
    for c in tb.get("channels") or []:
        cname = _fill(str(c["name"]).strip(), body.key)
        existing = _channel_by_name(db, ctx, cname)
        if c.get("create"):
            if existing is not None:
                db.rollback()
                return json_response(ResponseCode.CONFLICT, f"channel {cname} already exists")
        elif not _visible_channel(db, ctx, existing):
            db.rollback()
            return json_response(ResponseCode.BAD_REQUEST, f"channel {cname} is unknown")
        chans.append((c, cname, existing))
    start = tb.get("start", True) if body.start is None else bool(body.start)
    if body.start is True and tb.get("start") is False:
        start = True

    # --- channels to create go through upstream's channel event ---
    from app.routers.network import _emit_event_blocking
    from openagents.core.onm_events import Event
    agents = [v["ref"] for v in roles.values() if v["kind"] == "agent"]
    for i, (c, cname, existing) in enumerate(chans):
        if existing is None:
            payload = {"name": cname, "title": c.get("title") or cname, "visibility": "public", "participants": agents}
            if ctx.viewer.email:
                payload["sender_email"] = ctx.viewer.email
            src = f"openagents:{ctx.viewer.agent_name}" if ctx.viewer.is_agent else f"human:{ctx.viewer.email}"
            _emit_event_blocking(Event(type="network.channel.create", source=src, target="core", payload=payload),
                                 ctx.workspace, db, token=ctx.workspace.password_hash)
            ch = _channel_by_name(db, ctx, cname)
            if ch is None:
                return json_response(ResponseCode.CONFLICT, f"channel {cname} could not be created")
            chans[i] = (c, cname, ch)

    # --- one transaction for the rest ---
    created = {}
    project = Project(workspace_id=ctx.workspace.id, name=name, code_location=(body.code_location or "").strip()[:1000] or None,
                      status="active", created_by=ctx.viewer.label)
    db.add(project)
    db.flush()
    created["project"] = project.id
    _trec(db, ctx, "project.create", "project", project.id, project_id=project.id,
          diff=audit.created({"name": name, "template_id": t.id, "template_version": t.version}))
    members = {}

    def add_member(kind, ref, user_id, role):
        key = (kind, ref)
        if key in members:
            m = members[key]
            if role == "owner" and m.role != "owner":
                m.role = "owner"
            return m
        m = ProjectMember(project_id=project.id, member_kind=kind, role=role,
                          user_id=user_id if kind == "human" else None, agent_name=ref if kind == "agent" else None)
        db.add(m)
        db.flush()
        members[key] = m
        created.setdefault("members", []).append(m.id)
        _trec(db, ctx, "member.add", "project_member", m.id, project_id=project.id,
              diff=audit.created({"kind": kind, "ref": ref if kind == "agent" else ref, "role": role}))
        return m
    if ctx.viewer.is_agent:
        add_member("agent", ctx.viewer.agent_name, None, "owner")
    elif ctx.viewer.email:
        u = _resolve_human(db, ctx, ctx.viewer.email)
        if u is not None:
            add_member("human", u.email, u.id, "owner")
    project_roles = {m["role"]: m.get("project_role", "member") for m in tb.get("members") or []}
    for key, v in roles.items():
        m = add_member(v["kind"], v["ref"], v.get("user_id"), project_roles.get(key, "member"))
        v["member_id"] = m.id
    channel_ids = {}
    for c, cname, ch in chans:
        db.add(ProjectChannel(project_id=project.id, channel_id=ch.id))
        channel_ids[c["name"]] = ch.id
        channel_ids[cname] = ch.id
        created.setdefault("channels", []).append(ch.id)
        _trec(db, ctx, "channel.link", "channel", ch.id, project_id=project.id,
              diff=audit.created({"channel": cname, "created": bool(c.get("create"))}))
        if c.get("brief"):
            project.brief_channel_id = ch.id
    actor = ctx.viewer.label
    for d, doc in docs:
        if d["mode"] == "reference":
            r = DocReference(workspace_id=ctx.workspace.id, from_kind="project", from_id=project.id, to_doc_id=doc.id,
                             relation="reference", pinned_version=d.get("pinned_version"), created_by=actor)
            db.add(r)
            db.flush()
            created.setdefault("doc_references", []).append(r.id)
            _trec(db, ctx, "docref.create", "doc_reference", r.id, project_id=project.id,
                  diff=audit.created({"to_doc_id": doc.id, "pinned_version": d.get("pinned_version"), "from_template": True}))
        else:
            src = db.get(DocVersion, {"doc_id": doc.id, "version": d.get("pinned_version") or doc.current_version})
            kind = d.get("kind") if d.get("kind") in DOC_KINDS else doc.kind
            nd = new_doc(db, workspace_id=ctx.workspace.id, project_id=project.id, kind=kind, title=src.title,
                         body=src.body, fmt=doc.format, tags=list(doc.tags or []), actor=actor,
                         note=f"雛形「{t.name}」から写した（元 v{src.version}）",
                         source=("doc", doc.id, src.content_hash))
            created.setdefault("docs", []).append(nd.id)
            _trec(db, ctx, "doc.create", "doc", nd.id, project_id=project.id,
                  diff=audit.created({"kind": kind, "title": src.title, "version": 1, "source": f"{doc.id}@v{src.version}"}))
    for w in tb.get("workflows") or []:
        from app.oadev.workflows import StepSpec, _clean_steps
        steps, _ = _clean_steps([StepSpec(**s) for s in w["steps"]])
        wd = OadevWorkflowDefinition(workspace_id=ctx.workspace.id, project_id=project.id, name=str(w["name"]).strip()[:120],
                                     description=wi.clean_note(w.get("description")), steps=steps, version=1,
                                     max_returns=int(w.get("max_returns", 3)), status="active", created_by=actor,
                                     updated_by=actor)
        db.add(wd)
        db.flush()
        created.setdefault("workflows", []).append(wd.id)
        _trec(db, ctx, "workflow.create", "workflow_definition", wd.id, project_id=project.id,
              diff=audit.created({"name": wd.name, "steps": [s["key"] for s in steps], "from_template": True}))
    lines = _work(db, ctx, project, tb, roles, channel_ids, created) if start else {}
    snapshot = {**tb, "channels": [{**c, "name": cname} for c, cname, _ in chans]}
    x = Exp(workspace_id=ctx.workspace.id, template_id=t.id, template_version=t.version, project_id=project.id,
            snapshot=snapshot, bindings=roles, created=created, started=1 if start else 0,
            expanded_by=actor, note=wi.clean_note(body.note))
    db.add(x)
    db.flush()
    _trec(db, ctx, "template.expand", "template", t.id, project_id=project.id,
          diff=audit.created({"project_id": project.id, "version": t.version, "expansion_id": x.id, "start": start,
                              "bindings": {k: v["ref"] for k, v in roles.items()}}))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return json_response(ResponseCode.CONFLICT, "Expansion conflicted (a project with this name?); nothing was created")
    _notify(db, project, lines)
    return success_response({"expansion": _xout(x), "project_id": project.id})


def _xout(x: Exp) -> dict:
    return {"id": x.id, "template_id": x.template_id, "template_version": x.template_version, "project_id": x.project_id,
            "bindings": {k: v.get("ref") for k, v in (x.bindings or {}).items()}, "created": x.created,
            "started": bool(x.started), "expanded_by": x.expanded_by, "expanded_at": wi.iso(x.expanded_at)}


@router.post("/oadev/template-expansions/{xid}/start")
def start_expansion(xid: str, body: StartBody, db: Session = Depends(get_db),
                    x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    """start: false expansions — the owner starts them: assignments and initial tasks, one notice per assignee."""
    ctx, err = _load_view(db, body.network, x_workspace_token, authorization)
    if err:
        return err
    x = db.get(Exp, xid) if _is_uuid(xid) else None
    if x is None or str(x.workspace_id) != ctx.wid:
        return json_response(ResponseCode.NOT_FOUND, "Expansion not found")
    project = db.get(Project, x.project_id)
    if not wi.can_manage(db, ctx, project):
        return json_response(ResponseCode.FORBIDDEN, wi.MANAGE_HINT)
    res = db.execute(update(Exp).where(Exp.id == x.id, Exp.started == 0).values(started=1)
                     .execution_options(synchronize_session=False))
    if res.rowcount != 1:
        db.rollback()
        return json_response(ResponseCode.CONFLICT, "Already started")
    roles = dict(x.bindings or {})
    for v in roles.values():  # a bound member may have left meanwhile
        if not v.get("member_id") or db.get(ProjectMember, v["member_id"]) is None:
            db.rollback()
            return json_response(ResponseCode.CONFLICT, f"{v.get('ref')} is no longer a member; add them back first")
    channels = {}
    for c in (x.snapshot or {}).get("channels") or []:
        ch = _channel_by_name(db, ctx, c["name"])
        if ch is not None:
            channels[c["name"]] = ch.id
    created = dict(x.created or {})
    lines = _work(db, ctx, project, x.snapshot or {}, roles, channels, created)
    x.created = created
    _trec(db, ctx, "template.start", "template", x.template_id, project_id=project.id,
          diff={"started": [False, True], "expansion_id": [None, x.id]})
    db.commit()
    _notify(db, project, lines)
    db.refresh(x)
    return success_response({"expansion": _xout(x)})


# ---------------------------------------------------------------------------
# Decomposition templates
# ---------------------------------------------------------------------------

@router.post("/projects/{project_id}/tasks/{task_id}/decompose/from-template")
def decompose_from_template(project_id: str, task_id: str, body: FromTemplateBody, db: Session = Depends(get_db),
                            x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    from app.oadev.decomposition import DecomposeBody, ItemSpec, _task, create_plan
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, project_id)
    if err:
        return err
    parent = _task(db, project, task_id)
    if parent is None:
        return json_response(ResponseCode.NOT_FOUND, "Task not found")
    t = db.get(Tmpl, body.template_id) if _is_uuid(body.template_id) else None
    if t is None or str(t.workspace_id) != ctx.wid or t.kind != "decomposition" or t.status != "active":
        return json_response(ResponseCode.BAD_REQUEST, "template_id must be an active decomposition template")
    tb = t.body
    exp = db.execute(select(Exp).where(Exp.project_id == project.id).order_by(Exp.expanded_at.desc()).limit(1)).scalar_one_or_none()
    overrides = body.overrides or {}
    items = []
    for i in tb.get("items") or []:
        o = overrides.get(i["key"]) or {}
        mid = o.get("member_id")
        if not mid:
            a = i["assignee"]
            if a == "self":
                mid = next((m.id for m in db.execute(select(ProjectMember).where(ProjectMember.project_id == project.id))
                            .scalars() if wi.caller_is(db, ctx, m)), None)
            elif "phase" in a:
                row = db.execute(select(ProjectAssignment).where(ProjectAssignment.project_id == project.id,
                                                                 ProjectAssignment.phase == a["phase"])).scalar_one_or_none()
                mid = row.member_id if row else None
            elif "role" in a:
                mid = ((exp.bindings or {}).get(a["role"]) or {}).get("member_id") if exp else None
            else:
                ref = a["member"]
                q = select(ProjectMember).where(ProjectMember.project_id == project.id)
                for m in db.execute(q).scalars():
                    if (m.member_kind == "agent" and m.agent_name == ref) or wi.member_label(m, None) == ref:
                        mid = m.id
                if mid is None and "@" in ref:
                    from app.models import User
                    u = db.execute(select(User).where(User.email == ref.lower())).scalar_one_or_none()
                    m = db.execute(q.where(ProjectMember.user_id == u.id)).scalar_one_or_none() if u else None
                    mid = m.id if m else None
        if not mid:
            return json_response(ResponseCode.BAD_REQUEST, f"item {i['key']}: no member for assignee {i['assignee']}")
        items.append(ItemSpec(key=i["key"], title=i["title"], member_id=mid,
                              requirement=o.get("requirement", i.get("requirement")), phase=i.get("phase"),
                              note=i.get("note"), input_doc=o.get("input_doc", i.get("input_doc")),
                              input_doc_version=o.get("input_doc_version", i.get("input_doc_version"))))
    req = DecomposeBody(network=body.network, items=items,
                        note=body.note or tb.get("note") or f"雛形「{t.name}」v{t.version} から",
                        confirmation=body.confirmation or tb.get("confirmation"),
                        final_check=body.final_check or tb.get("final_check"),
                        max_returns=tb.get("max_returns", 3), supersede=body.supersede, adopt=body.adopt, cancel=body.cancel)
    resp = create_plan(db, ctx, project, parent, req)
    if isinstance(resp, dict) and resp.get("code") == 0:
        d = resp["data"]["decomposition"]
        _trec(db, ctx, "template.decompose_apply", "template", t.id, project_id=project.id,
              diff=audit.created({"decomposition_id": d["id"], "parent_task_id": parent.id, "version": t.version}))
        db.commit()
        resp["data"]["template"] = {"id": t.id, "version": t.version}
    return resp
