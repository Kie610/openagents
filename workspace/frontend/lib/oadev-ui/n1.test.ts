import { describe, expect, it } from 'vitest';
import { badgeOf, bySection, mergeCells } from './n1';
import type { InboxItem } from './client';

const item = (id: string, section: string, kind = 'acceptance', read = false) =>
  ({ id, kind, section, read, stalled: false, ref: { project_id: 'p' }, summary: { what: id, where: null, who: null }, actions: [], occurred_at: null, waiting_since: null }) as unknown as InboxItem;

describe('N1 badges', () => {
  it('red is a count, blue a dot, red wins, nothing is nothing', () => {
    expect(badgeOf({ red: 2, blue: true })).toEqual({ tone: 'red', n: 2 });
    expect(badgeOf({ red: 0, blue: true })).toEqual({ tone: 'blue' });
    expect(badgeOf({ red: 0, blue: false })).toBeNull();
    expect(badgeOf(undefined)).toBeNull();
  });
  it('a folder adds the red and keeps any blue', () => {
    expect(mergeCells([{ red: 1, blue: false }, { red: 0, blue: true }, undefined])).toEqual({ red: 1, blue: true });
    expect(badgeOf(mergeCells([{ red: 0, blue: true }]))).toEqual({ tone: 'blue' });
  });
  it('the inbox rows fall into their sections in order', () => {
    const s = bySection([item('a', 'action'), item('s', 'stopped', 'stall'), item('m', 'info', 'mention'), item('r', 'info', 'mention', true)]);
    expect(s.action.map((i) => i.id)).toEqual(['a']);
    expect(s.stopped.map((i) => i.id)).toEqual(['s']);
    expect(s.info.map((i) => i.id)).toEqual(['m', 'r']);
  });
});
