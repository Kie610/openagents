# OAdev turn-gate hook for the agent launcher (prototype 8)

The connector asks the backend `GET /v1/oadev/turn-gate` before each turn
and waits while a workflow approval holds the channel. All rules stay in the
backend; the connector change is one marked line in `base.js` plus the module
`packages/agent-connector/src/adapters/oadev-turn-gate.js`.

- Opt-in: nothing happens unless `~/.openagents/oadev-turn-gate.on` exists
  (or `OADEV_TURN_GATE=1`). `OADEV_TURN_GATE=0` forces it off.
- Held: the channel's worker waits (one status message), re-checks every
  30 s; a stop drops it. The backend records the hold and, when the
  approval is decided, posts a targeted message naming the held post, so a
  daemon restart (which loses the in-memory queue) does not lose the work.
- Fail-open: if the backend does not answer within 2 s the turn runs; the
  next call that gets through reports `unreachable_since` / `passed`, which
  the backend audits as `routing.turn_gate_fail_open`.
- `bit` (OADEV_PROXY_AGENTS) is exempt so it can keep notifying people.

## Install on the agents' host (NUCBOX, Windows)

    powershell -ExecutionPolicy Bypass -File workspace\operations\oadev\connector\apply.ps1 -DryRun
    powershell -ExecutionPolicy Bypass -File workspace\operations\oadev\connector\apply.ps1

Then restart the agent daemon from the OpenAgents launcher. Adapters run in
the daemon process, so only a full restart loads the hook — every agent on
the host (including the one doing the work) pauses for a few seconds. Plan
it like the trial swap.

Check: the backend's turn-gate answers `enforced: true` for calls from a
hooked agent.

## Undo

    powershell -ExecutionPolicy Bypass -File workspace\operations\oadev\connector\revert.ps1

and restart the daemon. Removing the flag alone already silences the hook
within a minute.

## After a launcher update

An update replaces `base.js` and drops the hook (`enforced` turns false).
Run `apply.ps1` again; it refuses if the update changed the hook point.

## Operating rule

Keep `COMPLETION_ROUTING_ENABLED` off on trial: when on, upstream routes
agent posts before the passive rule, around the fork's delivery role.
