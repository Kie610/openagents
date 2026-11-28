import { describe, expect, it } from 'vitest';
import type { GanttRow, InboxCounts, OverviewRow } from './client';
import {
  agingItems, barSpan, delta, duration, hiddenRows, projectProgress, rollupProgress, shouldRoll, taskProgress, timelineRows, timelineWindow, vitals, weekly,
} from './u10';

const g = (id: string, over: Partial<GanttRow> = {}): GanttRow => ({
  task_id: id, parent_id: null, title: id, status: 'requested', assignee: null, planned_start: null, due_date: null,
  started_at: null, completed_at: null, overdue: false, ...over,
});

describe('U10 W1 progress', () => {
  it('a task\'s % follows its state; reported-but-unverified is not 100', () => {
    expect(taskProgress('requested')).toBe(0);
    expect(taskProgress('in_progress')).toBe(50);
    expect(taskProgress('done', 'awaiting')).toBe(90);
    expect(taskProgress('done', 'verified')).toBe(100);
    expect(taskProgress('done')).toBe(100);
    expect(taskProgress('requested', 'cancelled')).toBeNull();
  });
  it('durations are inclusive; a same-day task is one day (no milestone flag exists); undated is null', () => {
    expect(duration('2026-11-24', '2026-11-26')).toBe(3);
    expect(duration('2026-11-24', '2026-11-24')).toBe(1);
    expect(duration('2026-11-26', '2026-11-24')).toBeNull();
    expect(duration(null, '2026-11-24')).toBeNull();
  });
  it('the parent is the duration-weighted mean, not the simple mean (Smartsheet: 1 day 100 % + 50 days 0 % = 2 %)', () => {
    const r = rollupProgress([
      { pct: 100, start: '2026-01-01', end: '2026-01-01' },   // one day each
      { pct: 0, start: '2026-01-02', end: '2026-01-02' },
    ]);
    expect(r.pct).toBe(50);
    const s = rollupProgress([
      { pct: 100, start: '2026-01-01', end: '2026-01-02' },   // 2 days
      { pct: 0, start: '2026-01-03', end: '2026-02-20' },     // 49 days
      { pct: 50, start: null, end: null },                    // undated: left out, counted
    ]);
    expect(s.pct).toBe(4);
    expect(s.excluded).toBe(1);
    expect([s.start, s.end]).toEqual(['2026-01-01', '2026-02-20']);   // the span, not the sum
  });
  it('the tree gets WBS codes, nested roll-ups, predecessors as codes, overdue only when late and unfinished', () => {
    const rows = [
      g('p', { title: '親' }),
      g('b0', { parent_id: 'p', item_key: 'c', title: 'c は最後' }),
      g('a', { parent_id: 'p', item_key: 'a', status: 'done', stage: 'verified', planned_start: '2026-11-24', due_date: '2026-11-25' }),
      g('b', { parent_id: 'p', item_key: 'b', status: 'in_progress', stage: 'in_progress', planned_start: '2026-11-26', due_date: '2026-11-27', after: ['a'] }),
      g('q'),
    ];
    const t = timelineRows(rows, '2026-11-28');
    expect(t.map((x) => x.code)).toEqual(['1', '1.1', '1.2', '1.3', '2']);
    expect(t[3].row.title).toBe('c は最後');            // plan order, not the server's row order
    const p = t[0];
    expect(p.summary).toBe(true);
    expect(p.pct).toBe(75);                       // (2×100 + 2×50) / 4
    expect([p.start, p.end]).toEqual(['2026-11-24', '2026-11-27']);
    expect(t[2].after).toEqual(['1.1']);
    expect(t[2].overdue).toBe(true);              // due 11/27, 50 %
    expect(t[1].overdue).toBe(false);             // done
  });
  it('R4: a parent and the project are R1 over every real task, not a mean of means (twin of test_oadev_u10.py)', () => {
    const n = timelineRows([
      g('P'), g('Q', { parent_id: 'P', item_key: 'b' }),
      g('x', { parent_id: 'P', item_key: 'a', stage: 'todo', planned_start: '2026-01-01', due_date: '2026-01-02' }),
      g('q1', { parent_id: 'Q', item_key: 'a', stage: 'todo', planned_start: '2026-01-01', due_date: '2026-01-01' }),
      g('q2', { parent_id: 'Q', item_key: 'b', status: 'done', stage: 'verified', planned_start: '2026-01-10', due_date: '2026-01-10' }),
    ], '2026-01-01');
    const by = new Map(n.map((x) => [x.row.task_id, x]));
    expect([by.get('Q')!.pct, by.get('Q')!.start, by.get('Q')!.end]).toEqual([50, '2026-01-01', '2026-01-10']);
    expect([by.get('P')!.pct, by.get('P')!.counted, projectProgress(n).pct]).toEqual([25, 3, 25]);   // not 42
    expect([...hiddenRows(n, new Set(['Q']))].sort()).toEqual(['q1', 'q2']);          // L3: collapsing Q hides its rows only
    expect([...hiddenRows(n, new Set(['P']))].sort()).toEqual(['Q', 'q1', 'q2', 'x']);
  });
  it('the project roll-up matches the server (test_oadev_u10.py has the twin case: 46)', () => {
    const t = timelineRows([
      g('p'),
      g('a', { parent_id: 'p', status: 'done', stage: 'awaiting', planned_start: '2026-01-01', due_date: '2026-01-03' }),
      g('b', { parent_id: 'p', stage: 'todo', planned_start: '2026-01-04', due_date: '2026-01-07' }),
      g('c', { status: 'done', planned_start: '2026-01-10', due_date: '2026-01-10' }),
      g('d', { status: 'in_progress' }),
    ], '2026-01-01');
    const top = projectProgress(t);
    expect([t[0].pct, top.pct, top.counted, top.excluded]).toEqual([39, 46, 3, 1]);
  });
  it('the axis runs Monday to Sunday and covers today; bars sit on day columns', () => {
    const t = timelineRows([g('a', { planned_start: '2026-11-26', due_date: '2026-11-27' })], '2026-11-28');
    const w = timelineWindow(t, '2026-11-28');
    expect(w).toEqual({ from: '2026-11-23', days: 7 });
    expect(barSpan(w.from, '2026-11-26', '2026-11-27')).toEqual({ left: 3, width: 2 });
    expect(barSpan(w.from, null, '2026-11-27')).toBeNull();
  });
});

describe('U10 H1 / M1', () => {
  it('vitals come from the inbox counts and the overview rows', () => {
    const counts = { total: 9, by_kind: { approval: 1, final_check: 1, verification: 2, acceptance: 1, stall: 3, mention: 1 }, by_project: {} } as InboxCounts;
    const rows = [{ in_progress: 4, tokens_7d: 1000 }, { in_progress: 2, tokens_7d: 500 }] as OverviewRow[];
    expect(vitals(counts, rows)).toEqual({ decisions: 5, stalled: 3, wip: 6, tokens7d: 1500 });
    expect(vitals(undefined, rows)).toBeNull();
  });
  it('a delta only against a known yesterday', () => {
    expect(delta(5, 3)).toEqual({ text: '▲ 2', dir: 'up' });
    expect(delta(1, 3)).toEqual({ text: '▼ 2', dir: 'down' });
    expect(delta(2, 2)?.dir).toBe('flat');
    expect(delta(2, null)).toBeNull();
  });
  it('weekly throughput and ages of items in progress', () => {
    const days = Array.from({ length: 14 }, (_, i) => ({ date: `2026-11-${String(i + 1).padStart(2, '0')}`, done: 1 }));
    expect(weekly(days).map((w) => w.done)).toEqual([7, 7]);
    const now = Date.parse('2026-11-28T12:00:00Z');
    const a = agingItems([g('x', { status: 'in_progress', started_at: '2026-11-28T10:00:00Z' }), g('y', { status: 'in_progress', started_at: '2026-11-27T12:00:00Z' }), g('z')], now);
    expect(a.map((i) => [i.id, i.hours])).toEqual([['y', 24], ['x', 2]]);
  });
  it('the number rolls only on a change, never at first paint or with reduced motion', () => {
    expect(shouldRoll(null, 5, false)).toBe(false);
    expect(shouldRoll(4, 5, false)).toBe(true);
    expect(shouldRoll(4, 5, true)).toBe(false);
    expect(shouldRoll(5, 5, false)).toBe(false);
  });
});
