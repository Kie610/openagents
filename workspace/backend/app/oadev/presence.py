"""How an agent's connection is shown (OAdev fork, Kie 2026-11-28).

Most agents connect through the agent connector and send heartbeats; for them the upstream rule
holds (online and a fresh heartbeat = connected, otherwise not connected — a mention will not start it).

Some agents are external and resident: they work through the API from outside (bit runs on Muse)
and never send a heartbeat. Showing them as 「未接続」 — and saying a mention 「起動しません」 — would be
wrong, so they get their own state, "external".

Which agents are external is chosen by agent type:

    OADEV_EXTERNAL_AGENT_TYPES   comma-separated agent types (default: "muse"; set it empty to turn this off)
"""

import os

ONLINE, OFFLINE, EXTERNAL = "online", "offline", "external"


def external_types() -> set:
    raw = os.environ.get("OADEV_EXTERNAL_AGENT_TYPES")
    return {t.strip().lower() for t in ("muse" if raw is None else raw).split(",") if t.strip()}


def is_external(member) -> bool:
    return (getattr(member, "agent_type", None) or "").strip().lower() in external_types()


def presence(member) -> str:
    """online / offline (upstream heartbeat rule) / external (resident outside, no heartbeat expected)."""
    from app.mods.workspace_mod import _member_is_online
    if is_external(member):
        return EXTERNAL
    return ONLINE if _member_is_online(member) else OFFLINE
