'use strict';
/**
 * OAdev fork (prototype 8): turn gate.
 *
 * base.js calls waitTurn() right before _handleMessage (one marked line,
 * "oadev-turn-gate"). All rules live in the backend
 * (GET /v1/oadev/turn-gate); this file only asks and obeys:
 *
 *  - allowed  → the turn runs.
 *  - held     → the channel's worker waits (status posted once), re-asking
 *               every RECHECK_MS; messages behind it stay queued in order.
 *               A stop (new stop generation) ends the wait and drops it.
 *               The backend also records the hold, so after a restart
 *               (which loses the in-memory queue) it re-wakes the agent
 *               once the approval is decided.
 *  - backend unreachable (TIMEOUT_MS) → fail-open: the turn runs, and the
 *               next call that gets through reports unreachable_since and
 *               how many turns passed, for the audit log.
 *
 * Opt-in: the hook does nothing (no request at all) unless enabled — by the
 * flag file ~/.openagents/oadev-turn-gate.on (written by the fork's apply
 * script, removed by revert) or OADEV_TURN_GATE=1. OADEV_TURN_GATE=0 forces
 * it off. So stock installs and the upstream test-suite are unaffected.
 */

const TIMEOUT_MS = 2000;
const RECHECK_MS = 30000;
const CLIENT = 'oadev-gate/1';
const FLAG = require('path').join(require('os').homedir(), '.openagents', 'oadev-turn-gate.on');
let _flag = { at: 0, on: false };

function enabled() {
  if (process.env.OADEV_TURN_GATE === '0') return false;
  if (process.env.OADEV_TURN_GATE === '1') return true;
  if (Date.now() - _flag.at > 60000) {
    let on = false;
    try { on = require('fs').existsSync(FLAG); } catch {}
    _flag = { at: Date.now(), on };
  }
  return _flag.on;
}

// per adapter instance: { since: ISO string | null, passed: number }
const outage = new WeakMap();

function _state(adapter) {
  let s = outage.get(adapter);
  if (!s) { s = { since: null, passed: 0 }; outage.set(adapter, s); }
  return s;
}

async function check(adapter, channel, msg, opts = {}) {
  const s = _state(adapter);
  const q = new URLSearchParams({
    network: adapter.workspaceId, channel, agent: adapter.agentName, client: CLIENT,
  });
  if (msg && msg.messageId) q.set('event_id', msg.messageId);
  if (s.since) { q.set('unreachable_since', s.since); q.set('passed', String(s.passed)); }
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), opts.timeoutMs || TIMEOUT_MS);
  try {
    const res = await (opts.fetch || fetch)(`${adapter.endpoint}/v1/oadev/turn-gate?${q}`, {
      headers: { 'X-Workspace-Token': adapter.token, 'X-Agent-Name': adapter.agentName },
      signal: ctrl.signal,
    });
    if (res.status === 404) return { allowed: true, gate: 'absent' }; // backend without the fork
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const body = await res.json();
    const data = (body && body.data) || {};
    s.since = null; s.passed = 0; // reported with this call
    return { allowed: data.allowed !== false, gate: 'ok', reasons: data.reasons || [] };
  } catch (e) {
    if (!s.since) s.since = new Date().toISOString();
    s.passed += 1;
    if (adapter._log) adapter._log(`turn-gate unreachable (${e.name === 'AbortError' ? 'timeout' : e.message}); fail-open`, 'warn');
    return { allowed: true, gate: 'fail_open' };
  } finally {
    clearTimeout(timer);
  }
}

/**
 * Resolve true when the turn may run, false when it was dropped by a stop
 * while waiting. `generation` is the stop generation the message belongs to.
 */
async function waitTurn(adapter, channel, msg, generation, opts = {}) {
  if (!(opts.enabled !== undefined ? opts.enabled : enabled())) return true;
  if (!channel || channel.startsWith('dm:')) return true;
  const recheck = opts.recheckMs || RECHECK_MS;
  const stopped = () => typeof adapter._stopGenerationFor === 'function'
    && generation !== undefined && adapter._stopGenerationFor(channel) !== generation;
  let told = false;
  for (;;) {
    const r = await check(adapter, channel, msg, opts);
    if (r.allowed) {
      if (told && adapter.sendStatus) {
        try { await adapter.sendStatus(channel, '承認されたので、保留していた作業を再開します。'); } catch {}
      }
      return true;
    }
    if (!told && adapter.sendStatus) {
      told = true;
      try {
        await adapter.sendStatus(channel, 'ワークフローの承認待ちのため、このチャンネルの作業を保留しています。承認されると再開します。');
      } catch {}
    }
    const until = Date.now() + recheck;
    while (Date.now() < until) {
      if (stopped()) return false;
      await new Promise((r2) => setTimeout(r2, Math.min(1000, recheck)));
    }
    if (stopped()) return false;
  }
}

module.exports = { waitTurn, check, enabled, TIMEOUT_MS, RECHECK_MS, CLIENT, FLAG };
