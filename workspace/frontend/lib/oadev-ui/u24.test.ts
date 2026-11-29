import { describe, expect, it } from 'vitest';
import type { Conversation } from './messages';
import { addLive, addNewer, addOlder, aroundWindow, AROUND, isAtHead, KEEP } from './u24';

const ev = (n: number) => ({ id: `e${String(n).padStart(4, '0')}`, type: 'workspace.message.posted', source: 'human:a@b', timestamp: n, payload: {} }) as never;
const range = (a: number, b: number) => Array.from({ length: b - a }, (_, i) => ev(a + i));
const ids = (c: { events: { id: string }[] }) => c.events.map((e) => e.id);

describe('U24 the window of a busy channel', () => {
  it('live posts join the window at the head and are only counted away from it', () => {
    const head = { events: range(100, 150), hasMore: true, atHead: true };
    expect(ids(addLive(head, [ev(150)])).at(-1)).toBe('e0150');
    const away = { events: range(10, 60), hasMore: true, atHead: false };
    const counted = addLive(addLive(away, [ev(150)]), [ev(151), ev(150)]);
    expect(counted.events).toBe(away.events);
    expect(counted.pendingNew).toBe(3);   // each arrival counted (the same id twice is the server's resend; rare)
    expect(isAtHead(undefined)).toBe(true);
    expect(isAtHead({ events: [], hasMore: false })).toBe(true);   // older data without the field: at the head
  });
  it('reading older keeps at most KEEP posts, dropping the newest end and leaving the head', () => {
    let c: Conversation = { events: range(1000, 1050), hasMore: true, atHead: true };
    for (let i = 1; i <= 5; i++) c = addOlder(c, range(1000 - 50 * i, 1050 - 50 * i), true);
    expect(c.events.length).toBe(300);
    expect(isAtHead(c)).toBe(true);
    c = addOlder(c, range(700, 750), true);
    expect(c.events.length).toBe(KEEP);
    expect(ids(c)[0]).toBe('e0700');
    expect(isAtHead(c)).toBe(false);            // the newest end was dropped: live posts are now counted
    const start = addOlder(c, range(650, 700), false);
    expect(start.hasMore).toBe(false);
  });
  it('reading newer drops the oldest end, and reaching the head joins it again', () => {
    let c: Conversation = { events: range(0, 300), hasMore: false, atHead: false, pendingNew: 4 };
    c = addNewer(c, range(300, 350), false);
    expect(c.events.length).toBe(KEEP);
    expect(ids(c)[0]).toBe('e0050');
    expect(c.hasMore).toBe(true);                // older posts were dropped: they can be read again
    expect(isAtHead(c)).toBe(false);
    const back = addNewer(c, range(350, 360), true);
    expect(isAtHead(back)).toBe(true);
    expect(back.pendingNew).toBeUndefined();     // at the head again: nothing waits to be counted
  });
  it('a jump shows the piece around the post, and knows whether it reaches the head', () => {
    const mid = aroundWindow(range(475, 501), true, range(501, 501 + AROUND));
    expect(ids(mid)).toContain('e0500');
    expect(isAtHead(mid)).toBe(false);
    const near = aroundWindow(range(975, 991), true, range(991, 995));
    expect(isAtHead(near)).toBe(true);
  });
});
