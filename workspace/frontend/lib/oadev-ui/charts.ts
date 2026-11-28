/**
 * OAdev new UI — chart geometry for the metrics (U5), free of React (tested).
 * One y-axis per chart; stacks are bottom-up in a fixed series order.
 */
import type { GanttRow, OverviewRow } from './client';

export interface Scale { (v: number): number; ticks: number[] }

/** A "nice" upper bound and ticks for a count / hours axis starting at 0. */
export function niceMax(max: number): { top: number; ticks: number[] } {
  if (!(max > 0)) return { top: 1, ticks: [0, 1] };
  const raw = max / 4;
  const pow = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((m) => m * pow).find((s) => s >= raw) ?? 10 * pow;
  const top = Math.ceil(max / step) * step;
  const ticks: number[] = [];
  for (let v = 0; v <= top + 1e-9; v += step) ticks.push(Math.round(v * 1000) / 1000);
  return { top, ticks };
}

export function linear(domainMax: number, rangePx: number, invert = true): (v: number) => number {
  return (v: number) => (invert ? rangePx - (v / domainMax) * rangePx : (v / domainMax) * rangePx);
}

/** Cumulative stack: for each row, [y0, y1] per key, bottom-up in `keys` order. */
export function stack<K extends string>(rows: Record<K, number>[], keys: K[]): { y0: number; y1: number }[][] {
  return rows.map((r) => {
    let acc = 0;
    return keys.map((k) => {
      const y0 = acc;
      acc += r[k] || 0;
      return { y0, y1: acc };
    });
  });
}

/** SVG path of a stacked band (upper edge left→right, lower edge right→left). */
export function bandPath(xs: number[], y0: number[], y1: number[]): string {
  if (xs.length === 0) return '';
  const top = xs.map((x, i) => `${i ? 'L' : 'M'}${x.toFixed(1)},${y1[i].toFixed(1)}`).join('');
  const bottom = xs.map((_, i) => xs.length - 1 - i).map((i) => `L${xs[i].toFixed(1)},${y0[i].toFixed(1)}`).join('');
  return `${top}${bottom}Z`;
}

export function linePath(xs: number[], ys: number[]): string {
  return xs.map((x, i) => `${i ? 'L' : 'M'}${x.toFixed(1)},${ys[i].toFixed(1)}`).join('');
}

/** Index of the data point nearest to a pointer x (for the hover crosshair). */
export function nearest(xs: number[], px: number): number {
  let best = 0;
  for (let i = 1; i < xs.length; i++) if (Math.abs(xs[i] - px) < Math.abs(xs[best] - px)) best = i;
  return best;
}

/** Day index of a date within [from, from + days) — for Gantt bars; clamps to the window. */
export function dayOffset(from: string, d: string | null | undefined, days: number): number | null {
  if (!d) return null;
  const a = Date.parse(`${from.slice(0, 10)}T00:00:00Z`);
  const b = Date.parse(`${d.slice(0, 10)}T00:00:00Z`);
  if (Number.isNaN(a) || Number.isNaN(b)) return null;
  return Math.max(0, Math.min(days, Math.round((b - a) / 86_400_000)));
}

export function shortDate(iso: string): string {
  const [, m, d] = iso.slice(0, 10).split('-');
  return `${Number(m)}/${Number(d)}`;
}

// ------------------------------------------------------------------ Gantt

/** Parents first, each followed by its children (indented); rows without any date go to the end. */
export function ganttOrder(rows: GanttRow[]): { dated: { row: GanttRow; depth: number }[]; undated: GanttRow[] } {
  const has = (r: GanttRow) => !!(r.planned_start || r.due_date || r.started_at);
  const ids = new Set(rows.map((r) => r.task_id));
  const kids = new Map<string, GanttRow[]>();
  for (const r of rows) if (r.parent_id && ids.has(r.parent_id)) kids.set(r.parent_id, [...(kids.get(r.parent_id) ?? []), r]);
  const out: { row: GanttRow; depth: number }[] = [];
  const undated: GanttRow[] = [];
  const walk = (r: GanttRow, depth: number) => {
    if (has(r) || kids.has(r.task_id)) out.push({ row: r, depth }); else undated.push(r);
    for (const c of kids.get(r.task_id) ?? []) walk(c, depth + 1);
  };
  for (const r of rows) if (!r.parent_id || !ids.has(r.parent_id)) walk(r, 0);
  return { dated: out, undated };
}

/** The window: covers every date shown, at least the range back and a week ahead. */
export function ganttWindow(rows: GanttRow[], today: string, rangeDays: number): { from: string; days: number } {
  const day = (s: string) => Date.parse(`${s.slice(0, 10)}T00:00:00Z`);
  const t = day(today);
  const all = rows.flatMap((r) => [r.planned_start, r.due_date, r.started_at, r.completed_at]).filter(Boolean).map((s) => day(s as string));
  const lo = Math.min(t - (rangeDays - 1) * 86_400_000, ...all);
  const hi = Math.max(t + 7 * 86_400_000, ...all);
  return { from: new Date(lo).toISOString().slice(0, 10), days: Math.round((hi - lo) / 86_400_000) + 1 };
}


// ------------------------------------------------------------------ cross-project overview

export type CrossCol = 'name' | 'progress_pct' | 'open' | 'in_progress' | 'stalled' | 'inbox' | 'waits' | 'throughput_7d' | 'cycle_median_30d_hours'
  | 'oldest_item_since' | 'tokens_7d' | 'last_activity';

export type CrossRow = OverviewRow & { inbox: number };

/** Sort value: timestamps sort by age (oldest = largest), missing values last. */
export function sortValue(r: CrossRow, c: CrossCol, now: number): number | string | null {
  if (c === 'name') return r.name;
  if (c === 'oldest_item_since' || c === 'last_activity') {
    const v = r[c];
    return v ? now - Date.parse(v) : null;
  }
  return (r[c] ?? null) as number | null;
}

export function sortRows(rows: CrossRow[], c: CrossCol, dir: 'asc' | 'desc', now: number = Date.now()): CrossRow[] {
  const sign = dir === 'asc' ? 1 : -1;
  return [...rows].sort((a, b) => {
    const x = sortValue(a, c, now), y = sortValue(b, c, now);
    if (x === null && y === null) return a.name.localeCompare(b.name);
    if (x === null) return 1;
    if (y === null) return -1;
    const d = typeof x === 'string' ? x.localeCompare(y as string) : (x as number) - (y as number);
    return d !== 0 ? d * sign : a.name.localeCompare(b.name);
  });
}

