"""Delivery result for one post (OAdev fork, prototype 8).

    GET /v1/oadev/routing/{event_id}?network=

Who the post woke (metadata.target_agents), why (metadata.oadev_routing,
written by app.oadev.routing), and any turns the connector held for it
(oadev_turn_holds). Visible to whoever can see the post's channel.
"""

import re
from typing import Optional

from fastapi import Depends, Header, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Channel, EventRecord
from app.oadev import workitems as wi
from app.oadev.models import OadevTurnHold
from app.oadev.projects_router import _load_view, _visible_channel, router
from app.response import ResponseCode, json_response, success_response


_MENTION = re.compile(r"(?<![\w.@])@([A-Za-z0-9][A-Za-z0-9_.\-]*[A-Za-z0-9_])")


def _member_is_online(m) -> bool:
    from app.mods.workspace_mod import _member_is_online as live   # upstream liveness: online and a fresh heartbeat
    return live(m)


from app.oadev.presence import is_external   # noqa: E402


def mention_states(content: str, by_name: dict, builtins) -> tuple:
    """U9 B-5: (offline, unknown) among the @names in a post — offline: a registered agent that is not
    connected (it will not start); unknown: no agent of that name (a typo, or not in the workspace).
    An external resident agent (presence.py, e.g. bit) has no heartbeat and is never offline.
    E-mail mentions (people) are left out."""
    offline, unknown = [], []
    for m in _MENTION.finditer(content or ""):
        name = m.group(1)
        if "@" in name or name.lower() in ("all", "here", "everyone", "agents", "channel"):
            continue
        tail = content[m.end():m.end() + 1]
        if tail == "@":   # an e-mail mention (@name@domain): a person
            continue
        agent = by_name.get(name)
        if agent is None:
            if name not in unknown:
                unknown.append(name)
        elif name not in builtins and not is_external(agent) and not _member_is_online(agent) and name not in offline:
            offline.append(name)
    return offline, unknown


@router.get("/oadev/routing/preview")
def routing_preview(network: str = Query(...), channel: str = Query(...), content: str = Query(""),
                    reply_to: Optional[str] = Query(None), db: Session = Depends(get_db),
                    x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    """Who a person's post would wake, before it is sent (U1 composer, read-only).

    A prediction of the deterministic parts only, made with the very functions
    the delivery uses: upstream's mention parser (_explicit_human_mentions,
    against the workspace's agents) and prototype 8's @agents, fill-in (decide)
    and fallback suppression for project channels. Mentions are resolved for
    the caller as a person (the composer is people-only). Where upstream's
    router would decide, it says so (`certain: false`). The truth after sending
    is GET /v1/oadev/routing/{event_id}.
    """
    from types import SimpleNamespace
    from app.models import WorkspaceMember
    from app.oadev import routing as rt
    from app.oadev.models import ProjectChannel
    ctx, err = _load_view(db, network, x_workspace_token, authorization)
    if err:
        return err
    ch = db.execute(select(Channel).where(Channel.workspace_id == ctx.workspace.id,
                                          Channel.name == channel)).scalar_one_or_none()
    if ch is None or not _visible_channel(db, ctx, ch):
        return json_response(ResponseCode.NOT_FOUND, "Channel not found")
    members = db.execute(select(WorkspaceMember).where(WorkspaceMember.workspace_id == ctx.workspace.id)).scalars().all()
    known = [m.agent_name for m in members if m.status != "removed" and m.agent_name]
    builtins = {m.agent_name for m in members if (m.agent_type or "") == "cloud:openagents"}
    present = rt._agents_in_channel(ch, builtins)

    def out(targets, rule, certain=True, reason=None):
        return success_response({"channel": ch.name, "targets": targets, "rule": rule, "certain": certain,
                                 "reason": reason, "participants": present})

    # the same functions, in the same order, that upstream and prototype 8 (app.oadev.routing) use for a person's post
    from app.mods.workspace_mod import _explicit_human_mentions, _extract_mentions
    from app.services.thread_agent_requests import request_access
    email = ctx.viewer.email
    by_name = {m.agent_name: m for m in members if m.status != "removed" and m.agent_name}
    # upstream: a person may only wake agents they may use here (yes / approval); "no" mentions are blocked
    access = {n: request_access(db, ctx.workspace.id, ch, m, email) for n, m in by_name.items()} if email else {}
    usable = [n for n in known if access.get(n) in ("yes", "approval")] if email else known
    blocked = [n for n in _extract_mentions(content or "", present) if access.get(n) == "no"] if email else []
    mentioned = [n for n in _explicit_human_mentions(content or "", usable) if n not in builtins]
    needs_approval = [n for n in mentioned if access.get(n) == "approval"]

    offline, unknown = mention_states(content or "", by_name, builtins)   # U9 B-5

    governed = db.execute(select(ProjectChannel.channel_id).where(ProjectChannel.channel_id == ch.id)).first() is not None
    has_mode = not ch.name.startswith(("dm:", "routine:", "routines:", "task:"))
    mode = ch.response_mode or "proactive"
    # U19: the roles called with @<handle>, each with its representative (None = nobody: the post will say so)
    from app.oadev.org import team_mentions
    teams = team_mentions(db, ch, content or "") if governed and has_mode else []
    team_agents = [t["representative"]["ref"] for t in teams
                   if t["representative"] and t["representative"]["kind"] == "agent"
                   and t["representative"]["ref"] not in builtins]

    def out(targets, rule, certain=True, reason=None):   # noqa: F811 — adds who was blocked / needs approval
        return success_response({"channel": ch.name, "targets": targets, "rule": rule, "certain": certain,
                                 "reason": reason, "participants": present, "blocked": blocked,
                                 "needs_approval": needs_approval, "offline": offline, "unknown": unknown,
                                 "teams": teams})
    if governed and has_mode and any(rt._has_token(content or "", t) for t in rt.all_agents_tokens()):
        if len(present) > rt.ALL_AGENTS_MAX:
            return out(list(dict.fromkeys(mentioned + team_agents)), "all_agents", reason="too_many")
        return out(list(dict.fromkeys(mentioned + present + team_agents)), "all_agents")
    if teams:
        missing = any(not t["representative"] for t in teams)
        return out(list(dict.fromkeys(mentioned + team_agents)), "team", reason="team_missing" if missing else None)
    if mentioned:
        return out(mentioned, "mention")
    if (ch.master_agent or None) and ch.master_agent in present:
        return out([ch.master_agent], "master")
    if governed and has_mode and mode == "passive":
        fake = SimpleNamespace(metadata={"reply_to": {"message_id": reply_to}} if reply_to else {})
        d = rt.decide(db, ctx.workspace, ch, fake, sender=None, builtins=builtins)
        return out(d.targets or [], d.rule or "passive", reason=d.reason)
    if mode == "passive":
        return out([], "passive", reason="no_mention")
    if governed and has_mode and len(present) >= 2 and not rt._router_available():
        return out([], "fallback_suppressed", reason="no_router")   # prototype 8 step 2: nobody, not the first participant
    return out(None, "router", certain=False, reason="router_or_fallback")


@router.get("/oadev/routing/{event_id}")
def routing_result(event_id: str, network: str = Query(...), db: Session = Depends(get_db),
                   x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, err = _load_view(db, network, x_workspace_token, authorization)
    if err:
        return err
    ev = db.execute(select(EventRecord).where(EventRecord.id == event_id,
                                              EventRecord.network_id == ctx.workspace.id)).scalar_one_or_none()
    target = (ev.target or "") if ev is not None else ""
    ch = None
    if target.startswith("channel/"):
        ch = db.execute(select(Channel).where(Channel.workspace_id == ctx.workspace.id,
                                              Channel.name == target[len("channel/"):])).scalar_one_or_none()
    if ev is None or ch is None or not _visible_channel(db, ctx, ch):
        return json_response(ResponseCode.NOT_FOUND, "Post not found")
    meta = ev.metadata_ or {}
    holds = db.execute(select(OadevTurnHold).where(OadevTurnHold.event_id == event_id)
                       .order_by(OadevTurnHold.held_at)).scalars().all()
    targets = [t for t in (meta.get("target_agents") or []) if t != "__no_response__"]
    from app.models import WorkspaceMember
    wm = {m.agent_name: m for m in db.execute(select(WorkspaceMember).where(
        WorkspaceMember.workspace_id == ctx.workspace.id)).scalars() if m.agent_name and m.status != "removed"}
    offline, unknown = mention_states(str((ev.payload or {}).get("content") or ""), wm,
                                      {n for n, m in wm.items() if (m.agent_type or "") == "cloud:openagents"})
    return success_response({
        "offline": offline, "unknown": unknown,   # U9 B-5: why a mention woke nobody
        "event_id": ev.id, "channel": ch.name, "source": ev.source,
        "target_agents": targets,
        "woke_nobody": not targets,
        "routing": meta.get("oadev_routing"),
        "upstream": {k: meta.get(k) for k in ("routing_decision", "router_unavailable", "informational", "loop_guard",
                                               "explicit_targets") if k in meta} or None,
        "holds": [{"agent": h.agent_name, "run_id": h.run_id, "approval_id": h.approval_id,
                   "held_at": wi.iso(h.held_at), "released_at": wi.iso(h.released_at), "outcome": h.outcome}
                  for h in holds],
    })
