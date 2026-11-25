'use strict';
// OAdev fork (prototype 8): the turn-gate hook that base.js calls before _handleMessage.
const { test } = require('node:test');
const assert = require('node:assert');
const http = require('node:http');
const { waitTurn, check } = require('../src/adapters/oadev-turn-gate');

function server(handler) {
  return new Promise((resolve) => {
    const calls = [];
    const s = http.createServer((req, res) => {
      calls.push(new URL(req.url, 'http://x'));
      handler(req, res, calls.length);
    });
    s.listen(0, '127.0.0.1', () => resolve({ s, calls, url: `http://127.0.0.1:${s.address().port}` }));
  });
}

function adapter(endpoint, extra = {}) {
  const statuses = [];
  return {
    endpoint, workspaceId: 'ws1', token: 'tok', agentName: 'agent-a', statuses,
    sendStatus: async (ch, text) => statuses.push(text),
    _log: () => {},
    _stopGenerationFor: () => 0,
    ...extra,
  };
}

const json = (res, data, status = 200) => { res.writeHead(status, { 'Content-Type': 'application/json' }); res.end(JSON.stringify({ code: 0, data })); };

test('allowed turn runs at once and identifies the hook', async () => {
  const { s, calls, url } = await server((req, res) => json(res, { allowed: true, reasons: [] }));
  try {
    assert.strictEqual(await waitTurn(adapter(url), 'ch', { messageId: 'e1' }, 0, { enabled: true }), true);
    const q = calls[0].searchParams;
    assert.strictEqual(q.get('channel'), 'ch');
    assert.strictEqual(q.get('agent'), 'agent-a');
    assert.strictEqual(q.get('event_id'), 'e1');
    assert.strictEqual(q.get('client'), 'oadev-gate/1');
  } finally { s.close(); }
});

test('held turn waits, says so once, and resumes when the gate opens', async () => {
  const { s, calls, url } = await server((req, res, n) => json(res, { allowed: n >= 3, reasons: [] }));
  try {
    const a = adapter(url);
    assert.strictEqual(await waitTurn(a, 'ch', { messageId: 'e1' }, 0, { recheckMs: 20, enabled: true }), true);
    assert.strictEqual(calls.length, 3);
    assert.strictEqual(a.statuses.length, 2);  // "held" once, "resuming" once
  } finally { s.close(); }
});

test('a stop during the hold drops the message', async () => {
  const { s, url } = await server((req, res) => json(res, { allowed: false, reasons: [{}] }));
  try {
    let gen = 0;
    const a = adapter(url, { _stopGenerationFor: () => gen });
    setTimeout(() => { gen = 1; }, 30);
    assert.strictEqual(await waitTurn(a, 'ch', { messageId: 'e1' }, 0, { recheckMs: 20, enabled: true }), false);
  } finally { s.close(); }
});

test('unreachable backend fails open fast and the next call reports it', async () => {
  const dead = adapter('http://127.0.0.1:9'); // nothing listens on the discard port
  const t0 = Date.now();
  assert.strictEqual((await check(dead, 'ch', {}, { timeoutMs: 300 })).gate, 'fail_open');
  assert.strictEqual((await check(dead, 'ch', {}, { timeoutMs: 300 })).allowed, true);
  assert.ok(Date.now() - t0 < 3000);
  const { s, calls, url } = await server((req, res) => json(res, { allowed: true }));
  try {
    dead.endpoint = url;
    await check(dead, 'ch', {});
    const q = calls[0].searchParams;
    assert.ok(q.get('unreachable_since'));
    assert.strictEqual(q.get('passed'), '2');
    await check(dead, 'ch', {});
    assert.strictEqual(calls[1].searchParams.get('unreachable_since'), null);  // reported once
  } finally { s.close(); }
});

test('a backend without the fork (404) and dm channels never block', async () => {
  const { s, calls, url } = await server((req, res) => json(res, {}, 404));
  try {
    assert.strictEqual(await waitTurn(adapter(url), 'ch', {}, 0, { enabled: true }), true);
    assert.strictEqual(await waitTurn(adapter(url), 'dm:x', {}, 0, { enabled: true }), true);
    assert.strictEqual(calls.length, 1);
  } finally { s.close(); }
});

test('off by default: no request without the flag file or OADEV_TURN_GATE=1', async () => {
  const { s, calls, url } = await server((req, res) => json(res, { allowed: false }));
  const prev = process.env.OADEV_TURN_GATE;
  try {
    process.env.OADEV_TURN_GATE = '0';
    assert.strictEqual(await waitTurn(adapter(url), 'ch', {}, 0), true);
    assert.strictEqual(calls.length, 0);
  } finally { s.close(); if (prev === undefined) delete process.env.OADEV_TURN_GATE; else process.env.OADEV_TURN_GATE = prev; }
});

test('base.js calls the hook right before _handleMessage (one marked line)', () => {
  const fs = require('node:fs');
  const src = fs.readFileSync(require.resolve('../src/adapters/base.js'), 'utf8');
  assert.strictEqual((src.match(/oadev-turn-gate/g) || []).length, 2);  // the comment and the require
  assert.match(src, /if \(await require\("\.\/oadev-turn-gate"\)\.waitTurn\(this, channel, current, generation\)\) await this\._handleMessage\(current\);/);
});
