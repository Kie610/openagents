"""Verified sender at the event entrance (OAdev fork, prototype 12, design memo §10-5).

OadevIdentityMod (transform, priority 10: after AuthMod 0, before WorkspaceMod 50)
looks at every `human:` event once:

* the request carried a verified person (bearer through verify_identity_claims):
  payload.sender_email / metadata.sender_email / an email-form sender_id are set
  to that email, and metadata.oadev_sender = {verified: true, user_id};
* it did not, but the event names an email (sender_email, sender_id,
  creator_email, owner_email, director_email): metadata.oadev_sender =
  {verified: false, claimed}. With OADEV_VERIFIED_SENDER=enforce those fields are
  removed (the display name stays), so nothing downstream — private ownership,
  the collaborator roster, push / notify, routing — trusts a self-declared
  address. The default is observe: mark only.

Every human_sender_email() call site is left as it is; they all read the
fields this mod settled.

    GET /v1/oadev/sender-checks?network=&days=7     admin / bit: what observe saw
"""

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import Depends, Header, Query
from openagents.core.onm_mods import TransformMod
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import EventRecord as EventRow, User

logger = logging.getLogger(__name__)

CLAIM_FIELDS = ("creator_email", "owner_email", "director_email")


def mode() -> str:
    return "enforce" if os.environ.get("OADEV_VERIFIED_SENDER", "observe").strip().lower() == "enforce" else "observe"


def _is_email(value) -> bool:
    if not isinstance(value, str):
        return False
    parts = value.strip().split("@")
    return len(parts) == 2 and all(parts) and not any(c.isspace() for c in value.strip())


class OadevIdentityMod(TransformMod):
    name = "oadev_identity"
    intercepts = []      # every event; only human: ones are touched
    priority = 10

    async def process(self, event, context):
        try:
            return self._process(event, context)
        except Exception:  # noqa: BLE001 — never break delivery
            logger.warning("oadev identity: skipped after an error", exc_info=True)
            return event

    def _process(self, event, context):
        if not (event.source or "").startswith("human:"):
            return event
        db = context.extra.get("db")
        if db is None:
            return event
        payload = event.payload if isinstance(event.payload, dict) else {}
        if event.payload is None:
            event.payload = payload
        if not isinstance(event.metadata, dict):
            event.metadata = {}
        meta = event.metadata
        bearer = context.extra.get("bearer_token")
        email = None
        if bearer:
            from app.services.access_model import caller_email
            email = caller_email(db, f"Bearer {bearer}")
        if email:
            payload["sender_email"] = email
            if "sender_email" in meta:
                meta["sender_email"] = email
            if _is_email(payload.get("sender_id")):
                payload["sender_id"] = email
            uid = db.execute(select(User.id).where(User.email == email)).scalar_one_or_none()
            meta["oadev_sender"] = {"verified": True, "user_id": uid}
            return event
        from app.services.message_identity import human_sender_email
        claimed = human_sender_email(payload, meta) or next(
            (payload.get(k).strip().lower() for k in CLAIM_FIELDS if _is_email(payload.get(k))), None)
        if not claimed:
            return event
        # Q3 (bit 2026-11-29): the decision post the server writes for a person who approved / rejected a request
        # (services/approvals.resolve, emitted without the request's bearer) is theirs: the route authenticated
        # them, recorded them as resolved_by and stamped this very event as the request's resolution_event_id.
        uid = _resolution_author(db, event, meta, claimed)
        if uid is not False:
            meta["oadev_sender"] = {"verified": True, "user_id": uid}
            return event
        meta["oadev_sender"] = {"verified": False, "claimed": claimed, "mode": mode()}
        if mode() == "enforce":
            for k in ("sender_email",) + CLAIM_FIELDS:
                payload.pop(k, None)
            meta.pop("sender_email", None)
            if _is_email(payload.get("sender_id")):
                payload.pop("sender_id", None)
        return event


def _resolution_author(db, event, meta, claimed):
    """The person's user id (or None) when this event is the server's own decision post for an approval that
    `claimed` resolved; False otherwise. A client post cannot match: the server stamps resolution_event_id with
    the id of the event it emits itself."""
    aid = meta.get("approval_id")
    eid = getattr(event, "id", None)
    if not aid or not eid:
        return False
    from app.models import ApprovalRequest
    a = db.get(ApprovalRequest, aid)
    if a is None or a.resolution_event_id != eid or (a.resolved_by or "").strip().lower() != claimed:
        return False
    return db.execute(select(User.id).where(User.email == claimed)).scalar_one_or_none()


_installed = False


def install(pipeline) -> None:
    global _installed
    if _installed or any(m.name == OadevIdentityMod.name for m in pipeline.mods):
        _installed = True
        return
    pipeline.add_mod(OadevIdentityMod())
    _installed = True


def _register_routes():
    from app.oadev.docs import _shared_manager
    from app.oadev.projects_router import _load_view, router
    from app.response import ResponseCode, json_response, success_response

    @router.get("/oadev/sender-checks")
    def sender_checks(network: str = Query(...), days: int = Query(7, ge=1, le=90), db: Session = Depends(get_db),
                      x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
        """What the sender check saw (to decide when observe can become enforce)."""
        ctx, err = _load_view(db, network, x_workspace_token, authorization)
        if err:
            return err
        if not _shared_manager(ctx):
            return json_response(ResponseCode.FORBIDDEN, "Only a workspace admin (or bit) reads the sender checks")
        since = int((datetime.now(timezone.utc) - timedelta(days=days)).timestamp() * 1000)
        rows = db.execute(select(EventRow.type, EventRow.source, EventRow.metadata_).where(
            EventRow.network_id == ctx.workspace.id, EventRow.timestamp >= since,
            EventRow.source.like("human:%"))).all()
        verified, unverified, unmarked = 0, {}, 0
        for typ, source, meta in rows:
            mark = (meta or {}).get("oadev_sender") if isinstance(meta, dict) else None
            if not mark:
                unmarked += 1
            elif mark.get("verified"):
                verified += 1
            else:
                key = (typ, (source or "").split(":", 1)[-1][:60], mark.get("claimed"))
                unverified[key] = unverified.get(key, 0) + 1
        return success_response({
            "mode": mode(), "days": days, "verified": verified, "unmarked_human_events": unmarked,
            "unverified": sum(unverified.values()),
            "unverified_by": [{"type": t, "source": s, "claimed": c, "count": n}
                              for (t, s, c), n in sorted(unverified.items(), key=lambda x: -x[1])][:50]})


_register_routes()
