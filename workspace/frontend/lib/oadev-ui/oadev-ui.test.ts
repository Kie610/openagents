import { describe, expect, it, vi } from 'vitest';
import { newPathForLegacy, parseScreen, paths } from './routes';
import { layoutMode, loadPanelMemory, panelDocked, savePanelMemory } from './panel';
import { backoff, RealtimeConnection, refreshDelay, routeEvent, tokenExpiry, type ConnStatus } from './realtime';
import { searchItems, type SearchItem } from './search';
import { formatSpan } from './format';
import { mergeEvents, recalledIds } from './messages';
import { qk } from './keys';
import { ot, jaJP } from './i18n';
import type { ONMEvent } from '@/lib/types';

vi.mock('@/lib/api', () => ({ workspaceApi: {} }));
import { withoutChannel } from './client';

describe('every screen has a URL', () => {
  const ws = 'kie-trial';
  it('round-trips each path through parseScreen', () => {
    expect(parseScreen(paths.home(ws))).toEqual({ kind: 'home', ws });
    expect(parseScreen(paths.inbox(ws))).toEqual({ kind: 'inbox', ws });
    expect(parseScreen(paths.other(ws))).toEqual({ kind: 'other', ws });
    expect(parseScreen(paths.channel(ws, 'channel-ab12'))).toEqual({ kind: 'conversation', ws, channel: 'channel-ab12' });
    expect(parseScreen(paths.channel(ws, 'channel-ab12', 'p1'))).toEqual({ kind: 'conversation', ws, projectId: 'p1', channel: 'channel-ab12' });
    expect(parseScreen(paths.project(ws, 'p1'))).toEqual({ kind: 'overview', ws, projectId: 'p1' });
    for (const s of ['tasks', 'issues', 'docs', 'team', 'workflows'] as const) {
      expect(parseScreen(paths.section(ws, 'p1', s))).toEqual({ kind: s, ws, projectId: 'p1' });
    }
  });
  it('encodes names and rejects what is not a screen', () => {
    expect(paths.channel('w s', 'a/b')).toBe('/w/w%20s/c/a%2Fb');
    expect(parseScreen('/w/w%20s/c/a%2Fb')).toEqual({ kind: 'conversation', ws: 'w s', channel: 'a/b' });
    expect(parseScreen('/w/x/p/p1/nope')).toEqual({ kind: 'unknown', ws: 'x' });
    expect(parseScreen('/kie-trial/threads/x')).toBeNull();
  });
  it('maps legacy paths to the new ones and back', () => {
    expect(newPathForLegacy('/kie-trial/threads/channel-1')).toBe('/w/kie-trial/c/channel-1');
    expect(newPathForLegacy('/kie-trial/settings/general')).toBe('/w/kie-trial');
    expect(newPathForLegacy('/w/kie-trial')).toBeNull();
    expect(paths.legacy(ws, 'channel-1')).toBe('/kie-trial/threads/channel-1?legacy=1');
  });
});

describe('right panel (B2)', () => {
  it('opens for conversations on wide screens only, and remembers per kind', () => {
    expect(panelDocked('conversation', 1440, {})).toBe(true);
    expect(panelDocked('conversation', 1279, {})).toBe(false);
    expect(panelDocked('conversation', 1440, { conversation: false })).toBe(false);
    expect(panelDocked('overview', 1440, {})).toBe(false);
    expect(panelDocked('home', 1440, { home: true })).toBe(false);   // nothing to show there yet
    expect(layoutMode(700)).toBe('narrow');
    expect(layoutMode(1000)).toBe('medium');
    expect(layoutMode(1280)).toBe('wide');
  });
  it('stores the memory and ignores junk', () => {
    const store = new Map<string, string>();
    const s = { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => { store.set(k, v); } };
    savePanelMemory(s, { conversation: false });
    expect(loadPanelMemory(s)).toEqual({ conversation: false });
    store.set('oadev-ui.panel', '{"conversation":"x","inbox":true}');
    expect(loadPanelMemory(s)).toEqual({ inbox: true });
    store.set('oadev-ui.panel', 'not json');
    expect(loadPanelMemory(s)).toEqual({});
  });
});

function jwt(expSeconds: number): string {
  const b = (o: object) => btoa(JSON.stringify(o)).replace(/=+$/, '').replace(/\+/g, '-').replace(/\//g, '_');
  return `${b({ alg: 'none' })}.${b({ exp: expSeconds })}.sig`;
}

class FakeES {
  static all: FakeES[] = [];
  onopen: ((ev: unknown) => void) | null = null;
  onerror: ((ev: unknown) => void) | null = null;
  onmessage: ((ev: { data: string }) => void) | null = null;
  closed = false;
  constructor(public url: string) { FakeES.all.push(this); }
  close() { this.closed = true; }
}

function harness(token = 'opaque') {
  FakeES.all = [];
  let now = 1_000_000;
  const timers: { at: number; fn: () => void; id: number }[] = [];
  let nextId = 1;
  const statuses: [ConnStatus, number | null][] = [];
  const events: unknown[] = [];
  const refresh = vi.fn(async () => 'fresh');
  let n = 0;
  const c = new RealtimeConnection({
    url: () => `u${++n}`,
    token: () => token,
    refresh,
    onEvent: (e) => events.push(e),
    onStatus: (s, r) => statuses.push([s, r]),
    open: (u) => new FakeES(u),
    now: () => now,
    setTimer: (fn, ms) => { const id = nextId++; timers.push({ at: now + ms, fn, id }); return id; },
    clearTimer: (id) => { const i = timers.findIndex((t) => t.id === id); if (i >= 0) timers.splice(i, 1); },
  });
  const advance = async (ms: number) => {
    const end = now + ms;
    for (let guard = 0; guard < 1000; guard++) {
      timers.sort((a, b) => a.at - b.at);
      const t = timers[0];
      if (!t || t.at > end) break;
      timers.shift();
      now = Math.max(now, t.at);   // each timer runs at its own time
      t.fn();
      for (let i = 0; i < 6; i++) await Promise.resolve();
    }
    now = end;
  };
  return { c, statuses, events, refresh, advance, timers, setNow: (v: number) => { now = v; }, last: () => FakeES.all[FakeES.all.length - 1] };
}

describe('realtime connection', () => {
  it('backs off, treats short-lived streams as failures, and refreshes the token after two failures', async () => {
    const h = harness();
    h.c.start();
    expect(h.last().url).toBe('u1');
    h.last().onopen?.({});
    expect(h.statuses.at(-1)).toEqual(['connecting', null]);   // not live until it stays open
    h.last().onerror?.({});                       // closed at once: a server without Redis
    expect(h.statuses.some(([st]) => st === 'live')).toBe(false);
    expect(h.statuses.at(-1)).toEqual(['offline', 1000]);
    await h.advance(1000);
    expect(h.last().url).toBe('u2');
    h.last().onerror?.({});
    expect(h.statuses.at(-1)).toEqual(['offline', 2000]);
    await h.advance(2000);
    expect(h.refresh).toHaveBeenCalledTimes(1);   // second failure in a row
    expect(h.last().url).toBe('u3');
    h.last().onerror?.({});
    expect(h.statuses.at(-1)).toEqual(['offline', 4000]);
    expect(backoff(10)).toBe(30_000);
  });
  it('passes events through, and a long-lived stream resets the backoff', async () => {
    const h = harness();
    h.c.start();
    h.last().onopen?.({});
    h.last().onmessage?.({ data: '{"type":"oadev.changed","kind":"task"}' });
    expect(h.statuses.at(-1)).toEqual(['live', null]);       // real traffic: live at once
    h.last().onmessage?.({ data: 'not json' });
    expect(h.events).toEqual([{ type: 'oadev.changed', kind: 'task' }]);
    await h.advance(60_000);
    h.last().onerror?.({});
    expect(h.statuses.at(-1)).toEqual(['offline', 1000]);
  });
  it('rebuilds the connection before the identity token expires', async () => {
    const now = 1_000_000;
    const token = jwt(Math.floor((now + 10 * 60_000) / 1000));   // expires in 10 minutes
    expect(tokenExpiry(token)).toBe(now + 10 * 60_000);
    expect(refreshDelay(token, now)).toBe(5 * 60_000);
    expect(tokenExpiry('opaque')).toBeNull();
    const h = harness(token);
    h.c.start();
    h.last().onopen?.({});
    await h.advance(5 * 60_000);
    expect(h.refresh).toHaveBeenCalledTimes(1);
    expect(FakeES.all[0].closed).toBe(true);
    expect(h.last().url).toBe('u2');
  });
  it('does not refresh early for a 30-day session (longer than setTimeout can hold)', async () => {
    const now = 1_000_000;
    const h = harness(jwt(Math.floor((now + 30 * 24 * 3600_000) / 1000)));
    h.c.start();
    h.last().onopen?.({});
    expect(h.timers.every((t) => t.at - now <= 6 * 3600_000)).toBe(true);
    await h.advance(24 * 3600_000);              // a day later: still no refresh, same connection
    expect(h.refresh).not.toHaveBeenCalled();
    expect(h.last().url).toBe('u1');
    await h.advance(29 * 24 * 3600_000 - 5 * 60_000 + 1000);   // just past the lead time: refreshed once
    expect(h.refresh).toHaveBeenCalledTimes(1);
  });
  it('stop closes everything', () => {
    const h = harness();
    h.c.start();
    h.c.stop();
    expect(h.last().closed).toBe(true);
    expect(h.timers).toHaveLength(0);
  });
});

describe('routing streamed events into the caches', () => {
  it('maps the event types', () => {
    expect(routeEvent({ type: 'oadev.changed', kind: 'task', target_id: 't1', project_id: 'p1' }))
      .toEqual({ type: 'changed', kind: 'task', targetId: 't1', projectId: 'p1' });
    const m = routeEvent({ type: 'workspace.message.posted', target: 'channel/channel-1', id: 'e1' });
    expect(m?.type === 'message' && m.channel).toBe('channel-1');
    expect(routeEvent({ type: 'workspace.message.posted', target: 'openagents:x' })).toBeNull();   // DM
    expect(routeEvent({ type: 'network.channel.create' })).toEqual({ type: 'channels' });
    expect(routeEvent({ type: 'workspace.approval.resolved' })?.type).toBe('changed');
    expect(routeEvent({ type: 'workspace.read_state' })).toBeNull();
  });
  it('scopes cache keys by workspace and person', () => {
    expect(qk.sidebar({ ws: 'a', who: 'kie@x' }, 'p1')).toEqual(['oadev-ui', 'a', 'kie@x', 'project', 'p1', 'sidebar']);
    expect(qk.sidebar({ ws: 'a', who: 'kie@x' }, 'p1').slice(0, 5)).toEqual([...qk.project({ ws: 'a', who: 'kie@x' }, 'p1')]);
  });
});

const ev = (id: string, ts: number, extra: Partial<ONMEvent> = {}): ONMEvent =>
  ({ id, type: 'workspace.message.posted', source: 'human:a', target: 'channel/c', payload: {}, metadata: {}, timestamp: ts, visibility: 'channel', ...extra });

describe('conversation cache', () => {
  it('merges by id in time order, so stream and poll do not duplicate', () => {
    const merged = mergeEvents([ev('b', 2), ev('a', 1)], [ev('b', 2), ev('c', 3)]);
    expect(merged.map((e) => e.id)).toEqual(['a', 'b', 'c']);
  });
  it('knows recalled messages', () => {
    const r = ev('r', 4, { type: 'workspace.message.recalled', payload: { recalled_message_id: 'b' } });
    expect([...recalledIds([ev('b', 2), r])]).toEqual(['b']);
  });
});

describe('Ctrl+K name search', () => {
  const items: SearchItem[] = [
    { id: '1', group: 'projects', label: '試作プロジェクト', href: '/1' },
    { id: '2', group: 'channels', label: '全体', hint: '試作プロジェクト channel-1', href: '/2' },
    { id: '3', group: 'channels', label: 'Ｄｅｓｉｇｎ review', href: '/3' },
  ];
  it('matches every word, folds width and case, label prefix first', () => {
    expect(searchItems(items, '全体').map((i) => i.id)).toEqual(['2']);
    expect(searchItems(items, '試作').map((i) => i.id)).toEqual(['1', '2']);
    expect(searchItems(items, 'design REV').map((i) => i.id)).toEqual(['3']);
    expect(searchItems(items, '').length).toBe(3);
    expect(searchItems(items, 'zzz')).toEqual([]);
  });
});

describe('small helpers', () => {
  it('formats spans with units', () => {
    expect(formatSpan(12 * 60_000)).toBe('12m');
    expect(formatSpan((51 * 60 + 3) * 60_000)).toBe('51h03m');
    expect(formatSpan((76 * 60) * 60_000)).toBe('3d04h');
  });
  it('fills dictionary placeholders', () => {
    expect(ot('chat.placeholder', { name: '#全体' })).toBe('#全体 へ送信');
    expect(Object.values(jaJP).every((v) => v.length > 0)).toBe(true);
  });
  it('drops the channel filter from the stream URL', () => {
    expect(withoutChannel('http://api/v1/events/stream?network=w&channel=&token=t')).toBe('http://api/v1/events/stream?network=w&token=t');
  });
});
