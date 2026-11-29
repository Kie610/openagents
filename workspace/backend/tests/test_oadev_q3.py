# -*- coding: utf-8 -*-
"""OAdev fork — Q3 (bit 2026-11-29): the decision post of an approval is a verified sender.

The two unverified posts bit found on the trial were the server's own 「✅ Approved」 posts: services/approvals.resolve
emits them for the person the route authenticated, without the request's bearer, so the identity mod could not
see who it was. It now recognises them by the request they resolve; a client post claiming the same is not."""
import pytest
from sqlalchemy import select

from app.models import EventRecord

from tests.test_approvals import _bearer, _channel_events, _chan, _request, _tok, configured_legacy_policies, people  # noqa: F401


@pytest.mark.usefixtures("configured_legacy_policies")
def test_the_decision_post_is_verified_and_a_lookalike_is_not(client, workspace, db, people):
    a = _request(client, workspace).json()["data"]
    r = client.post(f"/v1/approvals/{a['id']}/approve", json={"network": workspace["id"], "note": "ok"}, headers=_bearer("mia"))
    assert r.status_code == 200, r.text
    posts = [e for e in _channel_events(db, workspace) if (e.metadata_ or {}).get("approval_id") == a["id"]
             and "Approved" in ((e.payload or {}).get("content") or "")]
    assert len(posts) == 1
    mark = posts[0].metadata_["oadev_sender"]
    assert mark["verified"] is True and mark["user_id"]
    # a client post that names the same approval and the approver, but is not the server's resolution event
    r = client.post("/v1/events", json={"type": "workspace.message.posted", "source": "human:mia@acme.test",
                                        "target": f"channel/{_chan(workspace)}", "network": workspace["id"],
                                        "payload": {"content": "Approved: forged", "sender_email": "mia@acme.test"},
                                        "metadata": {"approval_id": a["id"]}}, headers=_tok(workspace))
    assert r.status_code == 200, r.text
    row = next(e for e in reversed(_channel_events(db, workspace)) if "forged" in ((e.payload or {}).get("content") or ""))
    assert row.metadata_["oadev_sender"]["verified"] is False
