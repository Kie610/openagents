#!/usr/bin/env python3
"""OAdev fork, prototype 6: token-usage collector (one pass).

Runs on the host where the agents run (NUCBOX, inside WSL), reads the CLIs'
own local logs and sends **numbers only** to POST /v1/oadev/usage. Never
sends message content. Standard library only.

Which sessions: only those listed in the connector's channel→session maps
(~/.openagents/sessions/<workspace>_<agent>[_codex].json), so a person's own
direct CLI use on the same machine is never counted. The maps only hold the
current session per channel, so every pass merges them into the state file
and keeps older sessions (session → agent, channel).

Sources (decision §9):
- claude-code: ~/.claude/projects/*/<session>.jsonl and
  .../<session>/subagents/*.jsonl. One assistant response is written as
  several lines sharing message.id with the same usage, so the key is
  message.id (summing lines would count ~2x). input_tokens excludes cache.
- codex: ~/.codex/sessions/**/rollout-*-<session>.jsonl, event_msg
  token_count. Uses last_token_usage (never the running total); the key is
  "<session>:<ordinal>"; an event whose running total did not move is a
  repeat and is skipped. Codex counts cached input inside input_tokens, so
  input_tokens is sent as input - cached (same meaning as Claude's).

Idempotent end to end: the server keeps the first value per
(source, external_id) and answers duplicate / conflict; file offsets in the
state file only save re-reading.

Environment: OADEV_API, OADEV_NETWORK, OADEV_TOKEN, OADEV_HOME (the agents'
home, e.g. /mnt/c/Users/Kie), OADEV_USAGE_STATE (state file),
OADEV_USAGE_REPORTER (default usage-collector), OADEV_SESSIONS_WORKSPACE
(whose session maps to read; default = OADEV_NETWORK), OADEV_USAGE_DRY_RUN=1
(parse and print, send nothing).
"""

import glob
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

OTHER_ADAPTERS = {"amp", "antigravity", "cline", "codebuddy", "commandcode", "copilot", "cursor", "gemini",
                  "goose", "hermes", "kimi", "kiro", "opencode", "openworker", "pi", "qwen-code"}
BATCH = 500


def env(name, default=None, required=False):
    v = os.environ.get(name, default)
    if required and not v:
        sys.exit(f"collect.py: {name} is required")
    return v


def load_state(path):
    try:
        with open(path, encoding="utf-8") as f:
            s = json.load(f)
    except (OSError, ValueError):
        s = {}
    s.setdefault("sessions", {})
    s.setdefault("files", {})
    return s


def save_state(path, state):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f)
    os.replace(tmp, path)


def merge_session_maps(home, workspace, state):
    """connector maps → state['sessions'][sid] = {agent, channel, kind}."""
    for path in glob.glob(os.path.join(home, ".openagents", "sessions", f"{workspace}_*.json")):
        rest = os.path.basename(path)[len(workspace) + 1:-len(".json")]
        if rest.endswith("_codex"):
            kind, agent = "codex", rest[:-len("_codex")]
        elif "_" in rest and rest.rsplit("_", 1)[1] in OTHER_ADAPTERS:
            continue  # not collected yet (e.g. antigravity)
        else:
            kind, agent = "claude-code", rest
        try:
            with open(path, encoding="utf-8") as f:
                mapping = json.load(f)
        except (OSError, ValueError):
            continue
        for channel, sid in (mapping or {}).items():
            if isinstance(sid, str) and sid:
                state["sessions"].setdefault(sid, {"agent": agent, "channel": channel, "kind": kind,
                                                   "first_seen": datetime.now(timezone.utc).isoformat()})


def read_new_lines(path, fstate):
    """Complete lines after the saved offset; returns (lines, new_offset)."""
    start = fstate.get("offset", 0)
    try:
        size = os.path.getsize(path)
    except OSError:
        return [], start
    if size < start:  # rewritten file: start over (the server dedupes)
        start = 0
    with open(path, "rb") as f:
        f.seek(start)
        data = f.read()
    end = data.rfind(b"\n")
    if end < 0:
        return [], start
    return data[:end + 1].decode("utf-8", errors="replace").splitlines(), start + end + 1


def claude_records(home, sid, meta, state, seen):
    out, pending = [], {}
    base = os.path.join(home, ".claude", "projects")
    files = glob.glob(os.path.join(base, "*", f"{sid}.jsonl")) + glob.glob(os.path.join(base, "*", sid, "subagents", "*.jsonl"))
    for path in files:
        fst = state["files"].setdefault(path, {})
        lines, off = read_new_lines(path, fst)
        for line in lines:
            if '"usage"' not in line:
                continue
            try:
                j = json.loads(line)
            except ValueError:
                continue
            msg = j.get("message") or {}
            usage, mid = msg.get("usage"), msg.get("id")
            if j.get("type") != "assistant" or not usage or not mid or msg.get("model") == "<synthetic>":
                continue
            if mid in seen:
                continue  # the same response on several lines
            seen.add(mid)
            details = usage.get("output_tokens_details") or {}
            out.append({
                "external_id": mid, "agent_name": meta["agent"], "occurred_at": j.get("timestamp"),
                "model": msg.get("model"), "session_id": sid, "channel": meta.get("channel"),
                "input_tokens": int(usage.get("input_tokens") or 0),
                "output_tokens": int(usage.get("output_tokens") or 0),
                "cache_read_tokens": int(usage.get("cache_read_input_tokens") or 0),
                "cache_write_tokens": int(usage.get("cache_creation_input_tokens") or 0),
                "reasoning_tokens": int(details.get("thinking_tokens") or 0),
            })
        pending[path] = off
    return out, pending


def codex_records(home, sid, meta, state, seen):
    out, pending = [], {}
    for path in glob.glob(os.path.join(home, ".codex", "sessions", "**", f"rollout-*{sid}.jsonl"), recursive=True):
        fst = state["files"].setdefault(path, {})
        lines, off = read_new_lines(path, fst)
        model, last_total = fst.get("model"), fst.get("last_total")
        for line in lines:
            try:
                j = json.loads(line)
            except ValueError:
                continue
            p = j.get("payload") or {}
            if j.get("type") == "turn_context" and p.get("model"):
                model = p["model"]
                continue
            if j.get("type") != "event_msg" or p.get("type") != "token_count":
                continue
            info = p.get("info") or {}
            last, total = info.get("last_token_usage"), info.get("total_token_usage")
            if not last:
                continue
            total_key = json.dumps(total, sort_keys=True)
            if total_key == last_total:
                continue  # a repeated event: the running total did not move
            last_total = total_key
            ext = f"{sid}:{j.get('ordinal', j.get('timestamp'))}"
            if ext in seen:
                continue
            seen.add(ext)
            cached = int(last.get("cached_input_tokens") or 0)
            out.append({
                "external_id": ext, "agent_name": meta["agent"], "occurred_at": j.get("timestamp"),
                "model": model, "session_id": sid, "channel": meta.get("channel"),
                "input_tokens": max(0, int(last.get("input_tokens") or 0) - cached),
                "output_tokens": int(last.get("output_tokens") or 0),
                "cache_read_tokens": cached,
                "cache_write_tokens": int(last.get("cache_write_input_tokens") or 0),
                "reasoning_tokens": int(last.get("reasoning_output_tokens") or 0),
            })
        pending[path] = (off, model, last_total)
    return out, pending


def post(api, token, network, source, reporter, records):
    body = json.dumps({"network": network, "source": source, "reporter": reporter, "records": records}).encode()
    req = urllib.request.Request(f"{api}/v1/oadev/usage", data=body, method="POST",
                                 headers={"Content-Type": "application/json", "X-Workspace-Token": token})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())["data"]


def main():
    api = env("OADEV_API", required=True).rstrip("/")
    network = env("OADEV_NETWORK", required=True)
    token = env("OADEV_TOKEN", required=True)
    home = env("OADEV_HOME", os.path.expanduser("~"))
    state_path = env("OADEV_USAGE_STATE", "/var/lib/oadev/usage.json")
    reporter = env("OADEV_USAGE_REPORTER", "usage-collector")
    dry = env("OADEV_USAGE_DRY_RUN") == "1"
    state = load_state(state_path)
    merge_session_maps(home, env("OADEV_SESSIONS_WORKSPACE", network), state)

    report = {"sessions": len(state["sessions"])}
    for source, reader in (("claude-code", claude_records), ("codex", codex_records)):
        records, pending, seen = [], {}, set()
        for sid, meta in state["sessions"].items():
            if meta.get("kind") != source:
                continue
            got, pend = reader(home, sid, meta, state, seen)
            records += got
            pending.update(pend)
        totals = {"records": len(records), "inserted": 0, "duplicate": 0, "conflict": 0, "rejected": 0}
        ok = True
        if not dry:
            for i in range(0, len(records), BATCH):
                try:
                    d = post(api, token, network, source, reporter, records[i:i + BATCH])
                except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
                    print(f"collect.py: {source}: send failed: {e}", file=sys.stderr)
                    ok = False
                    break
                for k in ("inserted", "duplicate", "conflict"):
                    totals[k] += d.get(k, 0)
                totals["rejected"] += len(d.get("rejected") or [])
        if ok and not dry:  # move offsets only once everything read was accepted
            for path, val in pending.items():
                fst = state["files"].setdefault(path, {})
                if source == "codex":
                    fst["offset"], fst["model"], fst["last_total"] = val
                else:
                    fst["offset"] = val
        report[source] = totals
    if not dry:
        save_state(state_path, state)
    print(json.dumps(report))


if __name__ == "__main__":
    main()
