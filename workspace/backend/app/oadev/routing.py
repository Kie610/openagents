"""Delivery role: safer fallback, rule-based fill-in, @agents (OAdev fork, prototype 8).

A transform mod at priority 60: after upstream's WorkspaceMod (50) has set
metadata.target_agents, before PersistenceMod (observe, 90) stores the
event. Registered with pipeline.add_mod() from the fork's import line, so
no upstream file changes. It never touches system: posts (the fork's own
deliveries already name their targets).

What it does, in order (decide() is the single place to swap the judge
later, e.g. for a model):

1. Sender removal, everywhere: an agent never wakes itself.
Steps 2-4 apply only to channels linked to a project (project_channels)
and never over an upstream deliberate assignment; step 1 applies everywhere.

2. Fallback suppression (proactive channels with no router key, or the
   router failing): an untargeted-by-mention post goes to nobody instead of
   the first participant (G29).
3. @agents (decision D6): a person's standalone @agents wakes every agent
   participant except the sender and built-ins, at most ALL_AGENTS_MAX; over
   that, nobody (recorded). @all keeps upstream's meaning (people only).
   The tokens come from OADEV_ALL_AGENTS_TOKENS (default "agents").
3b. Team mentions (U19): a person's @<role> reaches that role's representative only — an agent is
   woken (and joined), a person is mentioned (payload.mentioned_humans); a role with nobody usable is recorded
   in metadata.oadev_team_missing so the post says so. metadata.oadev_team keeps who was called.
4. Fill-in for a person's post in a passive channel that upstream left
   addressed to nobody — but not when that "nobody" was deliberate
   (informational / blocked / loop guard / addressed to people). At most one
   agent, first rule that yields exactly one wins; two or more candidates →
   nobody:
     workflow  a running oadev workflow in the channel whose current step's
               task is accepted / in_progress by an agent (waiting_approval
               → nobody: the gate would only hold it)
     reply     the post quotes (metadata.reply_to.message_id) an agent's post
     task      exactly one agent holds unfinished tasks in this channel
   Agent posts are never filled in (their chain stays "leading mention only").

Every decision is written to metadata.oadev_routing (stored with the event);
only a fill-in that wakes someone is also audited (routing.fill).

Operation note: keep COMPLETION_ROUTING_ENABLED off — when on, upstream
routes agent posts before the passive rule applies.
"""

import logging
import os
import re
from dataclasses import dataclass, field
from typing import List, Optional

from sqlalchemy import select

from openagents.core.onm_mods import TransformMod

logger = logging.getLogger(__name__)

NO_RESPONSE = "__no_response__"
ALL_AGENTS_MAX = 8
DELIBERATE_NOBODY = ("informational", "blocked_agents", "loop_guard", "system_notice")


def all_agents_tokens() -> list:
    return [t.strip().lstrip("@").lower() for t in os.environ.get("OADEV_ALL_AGENTS_TOKENS", "agents").split(",")
            if t.strip()]


def _has_token(content: str, token: str) -> bool:
    text = re.sub(r"```[\s\S]*?```|`[^`]*`", "", content or "")
    return bool(re.search(rf"(?<![\w.@+-])@{re.escape(token)}(?![\w@+-]|\.[\w])", text, re.IGNORECASE))


@dataclass
class Decision:
    targets: Optional[List[str]] = None   # None = leave upstream's targets as they are
    rule: Optional[str] = None
    candidates: List[str] = field(default_factory=list)
    reason: Optional[str] = None


def _agents_in_channel(channel, builtins: set) -> List[str]:
    return [p.agent_name for p in (channel.participants or [])
            if p.agent_name and p.agent_name != NO_RESPONSE and p.agent_name not in builtins]


def _workflow_candidates(db, ws_id, channel):
    from app.oadev.models import OadevWorkflowRun, OadevWorkflowStep, ProjectMember, ProjectTask
    runs = db.execute(select(OadevWorkflowRun).where(
        OadevWorkflowRun.workspace_id == ws_id, OadevWorkflowRun.channel_id == channel.id,
        OadevWorkflowRun.status.in_(("running", "waiting_approval")))).scalars().all()
    if any(r.status == "waiting_approval" for r in runs):
        return None, "waiting_approval"
    out = []
    for run in runs:
        row = db.execute(select(OadevWorkflowStep).where(
            OadevWorkflowStep.run_id == run.id, OadevWorkflowStep.step_key == run.current_step)
            .order_by(OadevWorkflowStep.attempt.desc()).limit(1)).scalar_one_or_none()
        t = db.get(ProjectTask, row.task_id) if row is not None and row.task_id else None
        m = db.get(ProjectMember, t.member_id) if t is not None and t.member_id else None
        if t is not None and t.status in ("accepted", "in_progress") and m is not None and m.member_kind == "agent":
            out.append(m.agent_name)
    return sorted(set(out)), None


def _reply_candidates(db, ws_id, event):
    from app.models import EventRecord
    ref = (event.metadata or {}).get("reply_to") or {}
    mid = ref.get("message_id") if isinstance(ref, dict) else None
    if not mid:
        return []
    src = db.execute(select(EventRecord.source).where(EventRecord.id == str(mid),
                                                      EventRecord.network_id == ws_id)).scalar_one_or_none()
    return [src[len("openagents:"):]] if src and src.startswith("openagents:") else []


def _task_candidates(db, channel):
    from app.oadev.models import UNFINISHED, ProjectMember, ProjectTask
    rows = db.execute(select(ProjectMember.agent_name).join(ProjectTask, ProjectTask.member_id == ProjectMember.id)
                      .where(ProjectTask.channel_id == channel.id, ProjectTask.status.in_(UNFINISHED),
                             ProjectMember.member_kind == "agent")).scalars().all()
    return sorted(set(r for r in rows if r))


def decide(db, workspace, channel, event, *, sender: Optional[str], builtins: set) -> Decision:
    """Fill-in for a person's post upstream left to nobody (rules 4 above)."""
    ws_id = str(workspace.id)
    present = set(_agents_in_channel(channel, builtins))
    for rule in ("workflow", "reply", "task"):
        if rule == "workflow":
            cands, stop = _workflow_candidates(db, ws_id, channel)
            if stop:
                return Decision(targets=None, rule=rule, reason=stop)
        elif rule == "reply":
            cands = _reply_candidates(db, ws_id, event)
        else:
            cands = _task_candidates(db, channel)
        cands = [c for c in cands if c != sender and c not in builtins]
        if len(cands) == 1:
            return Decision(targets=cands, rule=rule, candidates=cands,
                            reason="filled" if cands[0] in present else "filled_and_joined")
        if len(cands) > 1:
            return Decision(targets=None, rule=rule, candidates=cands, reason="ambiguous")
    return Decision(targets=None, reason="no_rule_matched")


def _router_available() -> bool:
    from app.config import config
    from app.mods.workspace_mod import _get_router_api_key
    return bool(config.ROUTER_LLM_ENABLED and _get_router_api_key())


def _completion_routing() -> bool:
    from app.config import config
    return bool(config.COMPLETION_ROUTING_ENABLED)


class OadevRoutingMod(TransformMod):
    name = "oadev_routing"
    intercepts = ["workspace.message.posted"]
    priority = 60

    async def process(self, event, context):
        try:
            return self._process(event, context)
        except Exception:  # noqa: BLE001 — never break message delivery
            logger.warning("oadev routing: skipped after an error", exc_info=True)
            return event

    def _process(self, event, context):
        source = event.source or ""
        if not (source.startswith("human:") or source.startswith("openagents:")):
            return event
        payload = event.payload or {}
        if (payload.get("message_type") or "chat") != "chat":
            return event
        target = event.target or ""
        if not target.startswith("channel/"):
            return event
        db, workspace = context.extra.get("db"), context.extra.get("workspace")
        if db is None or workspace is None:
            return event
        from app.models import Channel, WorkspaceMember
        channel = db.execute(select(Channel).where(Channel.workspace_id == workspace.id,
                                                   Channel.name == target[len("channel/"):])).scalar_one_or_none()
        if channel is None:
            return event
        meta = event.metadata if event.metadata is not None else {}
        event.metadata = meta
        # U19: who a team mention reached is the server's to say, never the sender's
        meta.pop("oadev_team", None)
        meta.pop("oadev_team_missing", None)
        before = list(meta.get("target_agents") or [])
        targets = [t for t in before if t != NO_RESPONSE]
        sender = source[len("openagents:"):] if source.startswith("openagents:") else None
        members = db.execute(select(WorkspaceMember).where(WorkspaceMember.workspace_id == workspace.id)).scalars().all()
        known = [m.agent_name for m in members if m.status != "removed"]
        builtins = {m.agent_name for m in members if (m.agent_type or "") == "cloud:openagents"}
        content = str(payload.get("content") or "")
        record = None

        # 1. an agent never wakes itself
        if sender and sender in targets:
            targets = [t for t in targets if t != sender]
            record = {"decided_by": "oadev", "reason": "sender_removed"}

        has_mode = not channel.name.startswith(("dm:", "routine:", "routines:", "task:"))
        mode = (channel.response_mode or "proactive")
        # Steps 2-4 are the fork's rules: they apply only to channels linked to a
        # project, and never over an upstream deliberate assignment (routing
        # choice, approved service request, completion routing).
        from app.oadev.models import ProjectChannel
        governed = has_mode and db.execute(select(ProjectChannel.channel_id).where(
            ProjectChannel.channel_id == channel.id)).first() is not None
        deliberate = bool(context.extra.get("routing_assignment_agent") or context.extra.get("approved_service_agent")
                          or meta.get("routing_decision") == "assign")
        if not governed or deliberate:
            if record is not None:
                record.setdefault("result", targets)
                meta["oadev_routing"] = record
                meta["target_agents"] = targets if targets else [NO_RESPONSE]
            return event
        from app.mods.workspace_mod import _explicit_human_mentions, _extract_leading_mention
        if sender:
            addressed = bool(_extract_leading_mention(content, known))
        else:
            addressed = bool(_explicit_human_mentions(content, known))

        # 2. fallback suppression (no router → upstream picked someone unasked)
        # (multi-agent channels only: with one agent, talking to it is the point)
        if has_mode and mode != "passive" and targets and not addressed and not meta.get("explicit_targets") \
                and len(_agents_in_channel(channel, builtins)) >= 2 \
                and not (sender and _completion_routing()) \
                and (meta.get("router_unavailable") or not _router_available()):
            record = {"decided_by": "oadev", "reason": "fallback_suppressed", "candidates": targets}
            targets = []

        # 3. @agents (people only)
        if not sender and has_mode:
            for token in all_agents_tokens():
                if _has_token(content, token):
                    everyone = [a for a in _agents_in_channel(channel, builtins)]
                    if len(everyone) > ALL_AGENTS_MAX:
                        record = {"decided_by": "oadev", "rule": "all_agents", "reason": "too_many",
                                  "candidates": everyone}
                    else:
                        targets = list(dict.fromkeys(targets + everyone))
                        record = {"decided_by": "oadev", "rule": "all_agents", "reason": "all_agents",
                                  "result": targets}
                    break

        # 3b. U19 team mentions (people only): @<role> reaches the role's representative only
        if not sender and has_mode:
            from app.oadev.org import team_mentions
            teams = team_mentions(db, channel, content)
            if teams:
                explicit = [n for n in _explicit_human_mentions(content, known) if n not in builtins]
                base = targets if (record or {}).get("rule") == "all_agents" else explicit
                reps = [t["representative"]["ref"] for t in teams
                        if t["representative"] and t["representative"]["kind"] == "agent"]
                targets = list(dict.fromkeys(base + [r for r in reps if r not in builtins]))
                from app.oadev.delivery import _ensure_channel_member
                for name in reps:
                    _ensure_channel_member(db, channel, name)
                humans = [t["representative"]["ref"] for t in teams
                          if t["representative"] and t["representative"]["kind"] == "human"]
                if humans:   # a person on the role is mentioned (their inbox), not an agent woken (T2)
                    payload["mentioned_humans"] = list(dict.fromkeys(list(payload.get("mentioned_humans") or []) + humans))
                    event.payload = payload
                missing = [{"unit_id": t["unit_id"], "name": t["name"], "handle": t["handle"]}
                           for t in teams if not t["representative"]]
                if missing:   # nobody usable on the role: the post says so (T3)
                    meta["oadev_team_missing"] = missing
                meta["oadev_team"] = teams
                record = {"decided_by": "oadev", "rule": "team", "reason": "team_missing" if missing else "team",
                          "candidates": reps}

        # 4. fill-in for a person's post in a passive channel left to nobody
        if not sender and has_mode and mode == "passive" and not targets and before == [NO_RESPONSE] \
                and record is None and not any(meta.get(k) for k in DELIBERATE_NOBODY):
            from app.mods.workspace_mod import _addresses_people_only
            if _addresses_people_only(event):
                record = {"decided_by": "upstream", "reason": "addressed_to_people"}
            else:
                d = decide(db, workspace, channel, event, sender=sender, builtins=builtins)
                record = {"decided_by": "oadev" if d.targets else "upstream", "rule": d.rule,
                          "candidates": d.candidates, "reason": d.reason}
                if d.targets:
                    targets = list(d.targets)
                    from app.oadev.delivery import _ensure_channel_member
                    for name in targets:
                        _ensure_channel_member(db, channel, name)
                    from app.oadev import audit
                    audit.record(db, None, "routing.fill", "event", event.id, workspace_id=workspace.id,
                                 actor=("system", "routing", "system:routing"),
                                 diff={"target_agents": [before, targets], "rule": [None, d.rule]},
                                 reason=f"channel {channel.name}")

        if record is not None:
            record.setdefault("result", targets)
            meta["oadev_routing"] = record
            meta["target_agents"] = targets if targets else [NO_RESPONSE]
        return event


_installed = False


def install(pipeline) -> None:
    """Register once on the shared pipeline (idempotent)."""
    global _installed
    if _installed or any(m.name == OadevRoutingMod.name for m in pipeline.mods):
        _installed = True
        return
    pipeline.add_mod(OadevRoutingMod())
    _installed = True
