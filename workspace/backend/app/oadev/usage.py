"""Token usage: ingestion and summary (OAdev fork, prototype 6).

    POST /v1/oadev/usage {network, source, reporter?, records: [...]}
    GET  /v1/oadev/usage/summary?network=&from=&to=&group_by=project,agent,model,day&tz=&project=&agent=

The backend has no usage data of its own; the main path is the collector
(workspace/operations/oadev/usage), which reads the CLIs' local logs on the
agents' host and sends numbers only. Records are idempotent on
UNIQUE(workspace_id, source, external_id): a resend is counted as
`duplicate`, a resend with different numbers as `conflict` — the first
value is kept, never overwritten.

Who may report (decision D4):
- token-only caller (the collector) naming a `reporter` listed in
  OADEV_USAGE_REPORTERS (default "usage-collector"); reported_by =
  "collector:<reporter>";
- an agent principal (X-Agent-Name), for its own agent_name only.
Anyone else is refused.

A record's channel (name or id) is resolved to its project through
project_channels when exactly one project links it; otherwise project_id
stays NULL ("unassigned"). No price table: only the tool's own
reported_cost_usd is kept, in its own column (decision D5).

Known gap: the backend's own router-LLM calls (app/mods/workspace_mod.py)
are not counted; capturing them needs an upstream change.
"""

import os
import re
from datetime import timedelta, timezone
from typing import List, Optional

from fastapi import Depends, Header, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Channel
from app.oadev.audit_routes import parse_time
from app.oadev.docs import _shared_manager
from app.oadev.models import Project, ProjectChannel, UsageRecord
from app.oadev.projects_router import _is_uuid, _load_view, router
from app.response import ResponseCode, json_response, success_response

MAX_RECORDS = 1000
MAX_DAYS = 93
TOKEN_FIELDS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "reasoning_tokens")
GROUPS = ("project", "agent", "model", "day")
_SOURCE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,39}$")


def usage_reporters() -> set:
    return {n.strip() for n in os.environ.get("OADEV_USAGE_REPORTERS", "usage-collector").split(",") if n.strip()}


class UsageItem(BaseModel):
    external_id: str
    agent_name: str
    occurred_at: str
    model: Optional[str] = None
    session_id: Optional[str] = None
    channel: Optional[str] = None  # channel name or id
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    reasoning_tokens: int = 0
    reported_cost_usd: Optional[float] = None


class UsageBatch(BaseModel):
    network: str
    source: str
    reporter: Optional[str] = None
    records: List[UsageItem]


# ---------------------------------------------------------------------------
# Ingestion
# ---------------------------------------------------------------------------

def _channel_project(db: Session, workspace_id, ref: Optional[str], cache: dict):
    """channel name/id → (channel_id, project_id | None)."""
    if not ref:
        return None, None
    if ref in cache:
        return cache[ref]
    q = select(Channel).where(Channel.workspace_id == workspace_id, Channel.status != "deleted")
    q = q.where(Channel.id == ref) if _is_uuid(ref) else q.where(Channel.name == ref)
    ch = db.execute(q).scalar_one_or_none()
    out = (None, None)
    if ch is not None:
        pids = db.execute(select(ProjectChannel.project_id).join(Project, Project.id == ProjectChannel.project_id)
                          .where(ProjectChannel.channel_id == ch.id, Project.workspace_id == workspace_id)).scalars().all()
        out = (ch.id, pids[0] if len(pids) == 1 else None)
    cache[ref] = out
    return out


def _numbers(x) -> tuple:
    return (x.agent_name, x.model or None) + tuple(int(getattr(x, f) or 0) for f in TOKEN_FIELDS)


@router.post("/oadev/usage")
def ingest_usage(
    body: UsageBatch,
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, err = _load_view(db, body.network, x_workspace_token, authorization)
    if err:
        return err
    v = ctx.viewer
    own = None
    if v.is_agent:
        own, reported_by = v.agent_name, v.label
    elif v.machine and body.reporter in usage_reporters():
        reported_by = f"collector:{body.reporter}"
    else:
        return json_response(ResponseCode.FORBIDDEN,
                             "Usage is reported by the collector (workspace token + an allowed reporter) "
                             "or by an agent for itself")
    if not _SOURCE.match(body.source or ""):
        return json_response(ResponseCode.BAD_REQUEST, "source: lowercase letters, digits, '.', '_', '-' (max 40)")
    if len(body.records) > MAX_RECORDS:
        return json_response(ResponseCode.BAD_REQUEST, f"At most {MAX_RECORDS} records per call")

    rejected, valid = [], []
    for i, r in enumerate(body.records):
        problem = None
        if not r.external_id or len(r.external_id) > 200 or not r.agent_name:
            problem = "external_id and agent_name are required"
        elif own is not None and r.agent_name != own:
            problem = "an agent may report only its own usage"
        elif any(int(getattr(r, f) or 0) < 0 for f in TOKEN_FIELDS):
            problem = "token counts must be >= 0"
        else:
            try:
                when = parse_time(r.occurred_at)
            except (ValueError, TypeError):
                when = None
            if when is None:
                problem = "occurred_at must be an ISO datetime"
        if problem:
            rejected.append({"index": i, "external_id": r.external_id, "error": problem})
        else:
            valid.append((r, when))

    ids = list({r.external_id for r, _ in valid})
    existing = {}
    for chunk in range(0, len(ids), 500):
        for row in db.execute(select(UsageRecord).where(
                UsageRecord.workspace_id == ctx.workspace.id, UsageRecord.source == body.source,
                UsageRecord.external_id.in_(ids[chunk:chunk + 500]))).scalars():
            existing[row.external_id] = row
    inserted = duplicate = conflict = 0
    conflicts, cache = [], {}
    for r, when in valid:
        prev = existing.get(r.external_id)
        if prev is not None:
            if _numbers(prev) == _numbers(r):
                duplicate += 1
            else:
                conflict += 1
                conflicts.append(r.external_id)
            continue
        channel_id, project_id = _channel_project(db, ctx.workspace.id, r.channel, cache)
        row = UsageRecord(
            workspace_id=ctx.workspace.id, project_id=project_id, channel_id=channel_id, agent_name=r.agent_name,
            model=r.model or None, session_id=r.session_id, source=body.source, external_id=r.external_id,
            occurred_at=when, reported_by=reported_by, reported_cost_usd=r.reported_cost_usd,
            **{f: int(getattr(r, f) or 0) for f in TOKEN_FIELDS})
        db.add(row)
        existing[r.external_id] = row
        inserted += 1
    try:
        db.commit()
    except IntegrityError:  # a concurrent report of the same keys: let the caller resend
        db.rollback()
        return json_response(ResponseCode.CONFLICT, "Another report of the same records landed first; resend")
    return success_response({"inserted": inserted, "duplicate": duplicate, "conflict": conflict,
                             "conflicts": conflicts[:50], "rejected": rejected[:50], "reported_by": reported_by})


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------

def _zone(tz: Optional[str]):
    """IANA name or ±HH:MM → tzinfo (fixed offsets need no tz database)."""
    if not tz or tz.upper() == "UTC":
        return timezone.utc, "UTC"
    m = re.fullmatch(r"([+-])(\d{2}):?(\d{2})", tz)
    if m:
        sign = 1 if m.group(1) == "+" else -1
        delta = timedelta(hours=int(m.group(2)), minutes=int(m.group(3))) * sign
        return timezone(delta), tz
    from zoneinfo import ZoneInfo
    return ZoneInfo(tz), tz


def _day_expr(db: Session, zone, start):
    """The one place where the DB dialect matters: a 'YYYY-MM-DD' bucket in `zone`."""
    offset = zone.utcoffset(start) or timedelta(0)
    minutes = int(offset.total_seconds() // 60)
    if db.get_bind().dialect.name == "postgresql":
        shifted = UsageRecord.occurred_at + timedelta(minutes=minutes)
        return func.to_char(func.timezone("UTC", shifted), "YYYY-MM-DD")
    return func.strftime("%Y-%m-%d", UsageRecord.occurred_at, f"{minutes:+d} minutes")


def _totals(cols) -> dict:
    return {**{f: int(cols[f] or 0) for f in TOKEN_FIELDS}, "records": int(cols["records"] or 0),
            "reported_cost_usd": float(cols["reported_cost_usd"]) if cols["reported_cost_usd"] is not None else None}


def usage_summary(db: Session, workspace_id, start, end, group_by: list, zone, *, project=None, agent=None) -> dict:
    """Every usage figure the API returns comes from here."""
    sums = [func.sum(getattr(UsageRecord, f)).label(f) for f in TOKEN_FIELDS]
    sums += [func.count(UsageRecord.id).label("records"), func.sum(UsageRecord.reported_cost_usd).label("reported_cost_usd")]
    cond = [UsageRecord.workspace_id == workspace_id, UsageRecord.occurred_at >= start, UsageRecord.occurred_at < end]
    if project == "none":
        cond.append(UsageRecord.project_id.is_(None))
    elif project:
        cond.append(UsageRecord.project_id == project)
    if agent:
        cond.append(UsageRecord.agent_name == agent)
    dims = {"project": UsageRecord.project_id, "agent": UsageRecord.agent_name, "model": UsageRecord.model,
            "day": _day_expr(db, zone, start) if "day" in group_by else None}
    keys = [dims[g].label(g) for g in group_by]
    q = select(*keys, *sums).where(*cond)
    if keys:
        q = q.group_by(*[dims[g] for g in group_by]).order_by(*[dims[g] for g in group_by])
    rows = db.execute(q).mappings().all()
    names = {}
    if "project" in group_by:
        pids = {r["project"] for r in rows if r["project"]}
        if pids:
            names = dict(db.execute(select(Project.id, Project.name).where(Project.id.in_(pids))).all())
    groups = []
    for r in rows:
        if r["records"] == 0:
            continue
        g = {k: r[k] for k in group_by}
        if "project" in g:
            g["project"] = {"id": g["project"], "name": names.get(g["project"])} if g["project"] else None
        groups.append({**g, **_totals(r)})
    total = db.execute(select(*sums).where(*cond)).mappings().one()
    unassigned = db.execute(select(*sums).where(*cond, UsageRecord.project_id.is_(None))).mappings().one()
    return {"groups": groups, "total": _totals(total), "unassigned": _totals(unassigned)}


@router.get("/oadev/usage/summary")
def summary(
    network: str = Query(...),
    start: Optional[str] = Query(None, alias="from"),
    end: Optional[str] = Query(None, alias="to"),
    group_by: Optional[str] = Query(None),
    tz: Optional[str] = Query(None),
    project: Optional[str] = Query(None),
    agent: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    ctx, err = _load_view(db, network, x_workspace_token, authorization)
    if err:
        return err
    if not _shared_manager(ctx):
        return json_response(ResponseCode.FORBIDDEN, "Only a signed-in workspace admin (or the proxy agent) can read usage")
    try:
        zone, tzname = _zone(tz)
    except Exception:  # noqa: BLE001 — unknown zone name
        return json_response(ResponseCode.BAD_REQUEST, "tz must be an IANA zone (e.g. Asia/Tokyo) or ±HH:MM")
    try:
        t_from, t_to = parse_time(start), parse_time(end)
    except ValueError:
        t_from = t_to = None
    if t_from is None or t_to is None:
        return json_response(ResponseCode.BAD_REQUEST, "from and to are required (ISO dates or datetimes)")
    # Plain dates are midnights in the requested zone.
    if start and len(start.strip()) == 10:
        t_from = t_from.replace(tzinfo=zone)
    if end and len(end.strip()) == 10:
        t_to = t_to.replace(tzinfo=zone)
    if not t_from < t_to or t_to - t_from > timedelta(days=MAX_DAYS):
        return json_response(ResponseCode.BAD_REQUEST, f"to must be after from, at most {MAX_DAYS} days apart")
    groups = [g.strip() for g in (group_by or "").split(",") if g.strip()]
    bad = [g for g in groups if g not in GROUPS] or ([g for g in groups if groups.count(g) > 1])
    if bad:
        return json_response(ResponseCode.BAD_REQUEST, f"group_by: any of {', '.join(GROUPS)}, each once")
    if project and project != "none" and not _is_uuid(project):
        return json_response(ResponseCode.BAD_REQUEST, "project must be a project id or 'none'")
    data = usage_summary(db, ctx.workspace.id, t_from, t_to, groups, zone, project=project, agent=agent)
    data.update({"from": t_from.isoformat(), "to": t_to.isoformat(), "tz": tzname, "group_by": groups})
    return success_response(data)
