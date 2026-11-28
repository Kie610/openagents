import { describe, expect, it } from 'vitest';
import { applyPin, canPinMore, PIN_LIMIT, pinLine, pinnedIds, sortPins, type PinRow } from './u21';

const ev = (id: string, content = '') => ({ id, source: 'human:a@b', timestamp: 0, payload: { content } }) as never;
const row = (id: string, at: string): PinRow => ({ event_id: id, pinned_by: 'a@b', pinned_at: at });

describe('U21 pins', () => {
  it('lists the newest pin first and knows which posts are pinned', () => {
    const rows = [row('x', '2026-11-29T01:00:00Z'), row('y', '2026-11-29T03:00:00Z'), row('z', '2026-11-29T02:00:00Z')];
    expect(sortPins(rows).map((r) => r.event_id)).toEqual(['y', 'z', 'x']);
    expect([...pinnedIds(rows)].sort()).toEqual(['x', 'y', 'z']);
    expect(pinnedIds(undefined).size).toBe(0);
  });
  it('stops at the channel limit', () => {
    expect(canPinMore(undefined)).toBe(true);
    expect(canPinMore(Array.from({ length: PIN_LIMIT - 1 }, (_, i) => row(String(i), '2026-11-29T00:00:00Z')))).toBe(true);
    expect(canPinMore(Array.from({ length: PIN_LIMIT }, (_, i) => row(String(i), '2026-11-29T00:00:00Z')))).toBe(false);
  });
  it('shows a pin or its removal at once, without doubling a post', () => {
    const one = applyPin(undefined, ev('x'), true, 'me@x', '2026-11-29T05:00:00Z');
    expect(one).toEqual([{ event_id: 'x', pinned_by: 'me@x', pinned_at: '2026-11-29T05:00:00Z', event: ev('x') }]);
    expect(applyPin(one, ev('x'), true, 'me@x').length).toBe(1);
    expect(applyPin(one, ev('x'), false, 'me@x')).toEqual([]);
  });
  it('a pinned post reads as one line, quotes left out', () => {
    expect(pinLine(ev('x', '> 引用\n本文の\n  続き'))).toBe('本文の 続き');
    expect(pinLine(ev('x', 'あ'.repeat(100)), 10)).toBe(`${'あ'.repeat(10)}…`);
    expect(pinLine(null)).toBe('');
  });
});
