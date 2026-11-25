"""Delivery result for one post (OAdev fork, prototype 8).

    GET /v1/oadev/routing/{event_id}?network=

Who the post woke (metadata.target_agents), why (metadata.oadev_routing,
written by app.oadev.routing), and any turns the connector held for it
(oadev_turn_holds). Visible to whoever can see the post's channel.
"""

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
    return success_response({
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
