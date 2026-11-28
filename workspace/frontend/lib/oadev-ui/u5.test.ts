import { describe, expect, it } from 'vitest';
import { bandPath, dayOffset, ganttOrder, ganttWindow, linePath, nearest, niceMax, shortDate, sortRows, stack, type CrossRow } from './charts';
import type { GanttRow } from './client';
import { paths, parseScreen } from './routes';
import { hasPanel } from './panel';

const g = (id: string, o: Partial<GanttRow> = {}): GanttRow => ({
  task_id: id, parent_id: null, title: id, status: 'requested', assignee: null,
  planned_start: null, due_date: null, started_at: null, completed_at: null, overdue: false, ...o,
});

describe('U5 chart geometry', () => {
  it('picks a round axis top from 0', () => {
    expect(niceMax(0)).toEqual({ top: 1, ticks: [0, 1] });
    expect(niceMax(7)).toEqual({ top: 8, ticks: [0, 2, 4, 6, 8] });
    expect(niceMax(37).top).toBe(40);
    expect(niceMax(1234).ticks.at(-1)).toBe(niceMax(1234).top);
  });

  it('stacks bottom-up in the given order and draws closed bands', () => {
    const s = stack([{ a: 1, b: 2 }, { a: 0, b: 3 }], ['a', 'b']);
    expect(s).toEqual([[{ y0: 0, y1: 1 }, { y0: 1, y1: 3 }], [{ y0: 0, y1: 0 }, { y0: 0, y1: 3 }]]);
    expect(bandPath([0, 10], [5, 5], [1, 2])).toBe('M0.0,1.0L10.0,2.0L10.0,5.0L0.0,5.0Z');
    expect(linePath([0, 10], [3, 4])).toBe('M0.0,3.0L10.0,4.0');
    expect(bandPath([], [], [])).toBe('');
  });

  it('finds the nearest point and places days in a window', () => {
    expect(nearest([0, 10, 20], 14)).toBe(1);
    expect(nearest([0, 10, 20], 99)).toBe(2);
    expect(dayOffset('2026-11-01', '2026-11-04T10:00:00Z', 30)).toBe(3);
    expect(dayOffset('2026-11-01', '2026-10-01', 30)).toBe(0);           // clamped
    expect(dayOffset('2026-11-01', null, 30)).toBeNull();
    expect(shortDate('2026-11-27')).toBe('11/27');
  });
});

describe('U5 Gantt', () => {
  it('puts children under their parent and undated tasks at the end', () => {
    const rows = [g('p', { planned_start: '2026-11-20' }), g('x'), g('c1', { parent_id: 'p', started_at: '2026-11-21T00:00:00Z' }),
      g('c2', { parent_id: 'p' }), g('s', { parent_id: 'gone', due_date: '2026-11-30' })];
    const { dated, undated } = ganttOrder(rows);
    expect(dated.map((d) => [d.row.task_id, d.depth])).toEqual([['p', 0], ['c1', 1], ['s', 0]]);
    expect(undated.map((r) => r.task_id)).toEqual(['c2', 'x']);      // in walk order
  });

  it('covers the range back, a week ahead, and every date shown', () => {
    expect(ganttWindow([], '2026-11-27', 14)).toEqual({ from: '2026-11-14', days: 21 });
    const w = ganttWindow([g('a', { planned_start: '2026-10-01', due_date: '2026-12-31' })], '2026-11-27', 14);
    expect(w).toEqual({ from: '2026-10-01', days: 92 });
  });
});

describe('U5 cross-project overview', () => {
  const row = (name: string, o: Partial<CrossRow> = {}): CrossRow => ({
    project_id: name, name, open: 0, in_progress: 0, stalled: 0, waits: 0, oldest_wait_since: null, throughput_7d: 0,
    cycle_median_30d_hours: null, oldest_item_since: null, tokens_7d: 0, last_activity: null, inbox: 0, ...o,
  });
  const now = Date.parse('2026-11-27T12:00:00Z');

  it('sorts by any column; missing values go last either way', () => {
    const rows = [row('b', { open: 3, cycle_median_30d_hours: 5 }), row('a', { open: 3 }), row('c', { open: 9, cycle_median_30d_hours: 2 })];
    expect(sortRows(rows, 'open', 'desc', now).map((r) => r.name)).toEqual(['c', 'a', 'b']);   // ties by name
    expect(sortRows(rows, 'cycle_median_30d_hours', 'asc', now).map((r) => r.name)).toEqual(['c', 'b', 'a']);
    expect(sortRows(rows, 'cycle_median_30d_hours', 'desc', now).map((r) => r.name)).toEqual(['b', 'c', 'a']);
    expect(sortRows(rows, 'name', 'asc', now).map((r) => r.name)).toEqual(['a', 'b', 'c']);
  });

  it('sorts timestamps by age: the oldest item first when descending', () => {
    const rows = [row('new', { oldest_item_since: '2026-11-27T00:00:00Z' }), row('old', { oldest_item_since: '2026-11-01T00:00:00Z' })];
    expect(sortRows(rows, 'oldest_item_since', 'desc', now).map((r) => r.name)).toEqual(['old', 'new']);
  });

  it('has its own URL, and a panel only when a row is selected', () => {
    expect(paths.cross('w1')).toBe('/w/w1');          // home v2: the overview is the home's first tab
    expect(parseScreen('/w/w1/overview')?.kind).toBe('cross');
    expect(hasPanel('cross', false)).toBe(false);
    expect(hasPanel('cross', true)).toBe(true);
    expect(paths.tasks('w1', 'p1', { view: 'metrics', range: '14d' })).toBe('/w/w1/p/p1/tasks?view=metrics&range=14d');
    expect(paths.tasks('w1', 'p1', { view: 'wbs' })).toBe('/w/w1/p/p1/tasks?view=wbs');   // the Gantt is in the WBS now
  });
});
