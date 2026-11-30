/**
 * OAdev new UI — U10 helpers, free of React (tested).
 *
 * W1 timeline: the tree in WBS order, progress per task, the parent's progress
 * as a duration-weighted mean (MS Project / Smartsheet / TeamGantt: Σ(d×p)/Σd,
 * milestones and undated children left out), the summary span, the time axis.
 * H1 / M1: the vital figures and their day-over-day deltas.
 */
import type { GanttRow, InboxCounts, OverviewRow } from './client';

const DAY = 86_400_000;
const day = (s: string) => Date.parse(`${s.slice(0, 10)}T00:00:00Z`);
const iso = (t: number) => new Date(t).toISOString().slice(0, 10);

// ------------------------------------------------------------------ progress (W1)

/**
 * Progress of one task, from its state (案1, no migration): requested / accepted 0, in progress 50,
 * reported but not yet verified 90, verified / done 100. Cancelled → null (out of the roll-up).
 */
export function taskProgress(status: string, stage?: string | null): number | null {
  if (stage === 'cancelled' || status === 'declined') return null;
  if (stage === 'verified') return 100;
  if (stage === 'awaiting') return 90;
  if (stage === 'in_progress') return 50;
  if (stage === 'accepted' || stage === 'todo') return 0;
  return { done: 100, in_progress: 50, accepted: 0, requested: 0 }[status] ?? 0;
}

/**
 * Days a task spans (inclusive), or null when it has no full period (undated or reversed). With dates only,
 * start = end is a one-day task (as MS Project counts it), not a milestone: there is no milestone flag on a
 * task, so nothing is treated as zero-length (found on the trial project, 2026-11-28).
 */
export function duration(start: string | null | undefined, end: string | null | undefined): number | null {
  if (!start || !end) return null;
  const d = (day(end) - day(start)) / DAY;
  return d < 0 ? null : d + 1;
}

export interface Rollup { pct: number | null; start: string | null; end: string | null; counted: number; excluded: number }

/**
 * A parent's progress: Σ(duration × pct) / Σ duration over its children with a period
 * (milestones and undated children are excluded and counted, R1・R2); its span is the
 * earliest start to the latest end of the children (R3), not their sum.
 */
export function rollupProgress(children: { pct: number | null; start: string | null; end: string | null }[]): Rollup {
  let num = 0, den = 0, counted = 0, excluded = 0;
  let lo: number | null = null, hi: number | null = null;
  for (const c of children) {
    if (c.start) lo = lo === null ? day(c.start) : Math.min(lo, day(c.start));
    if (c.end) hi = hi === null ? day(c.end) : Math.max(hi, day(c.end));
    const d = duration(c.start, c.end);
    if (c.pct === null) continue;
    if (!d) { excluded += 1; continue; }
    num += d * c.pct;
    den += d;
    counted += 1;
  }
  return { pct: den ? Math.round(num / den) : null, start: lo === null ? null : iso(lo), end: hi === null ? null : iso(hi), counted, excluded };
}

// ------------------------------------------------------------------ the tree (W1)

export interface TimelineRow {
  row: GanttRow; code: string; depth: number; parent: GanttRow | null; children: string[];
  pct: number | null; start: string | null; end: string | null; summary: boolean; excluded: number;
  /** a summary: how many real tasks below it went into its % (R4) */
  counted: number;
  milestone: boolean; overdue: boolean; after: string[];
}

/**
 * Rows in WBS order (1, 1.1, 1.2, 2 …) with codes, depth, progress and spans; a parent's progress and
 * span roll up from its children (deepest first, so nested parents roll up their own parents too).
 */
export function timelineRows(rows: GanttRow[], today: string): TimelineRow[] {
  const ids = new Set(rows.map((r) => r.task_id));
  const kids = new Map<string, GanttRow[]>();
  for (const r of rows) if (r.parent_id && ids.has(r.parent_id)) kids.set(r.parent_id, [...(kids.get(r.parent_id) ?? []), r]);
  // siblings in plan order (item key a, b, c …), then by planned start
  for (const list of kids.values()) list.sort((x, y) => (x.item_key ?? '').localeCompare(y.item_key ?? '') || (x.planned_start ?? '').localeCompare(y.planned_start ?? ''));
  const byId = new Map(rows.map((r) => [r.task_id, r]));
  const out: TimelineRow[] = [];
  const codeOf = new Map<string, string>();
  const walk = (r: GanttRow, code: string, depth: number) => {
    codeOf.set(r.task_id, code);
    const ch = kids.get(r.task_id) ?? [];
    out.push({
      row: r, code, depth, parent: r.parent_id ? byId.get(r.parent_id) ?? null : null, children: ch.map((c) => c.task_id),
      pct: null, start: r.planned_start, end: r.due_date, summary: ch.length > 0, excluded: 0, counted: 0, milestone: false, overdue: false, after: [],
    });
    ch.forEach((c, i) => walk(c, `${code}.${i + 1}`, depth + 1));
  };
  let n = 0;
  for (const r of rows) if (!r.parent_id || !ids.has(r.parent_id)) walk(r, String(++n), 0);
  const at = new Map(out.map((x) => [x.row.task_id, x]));
  const leaves = (x: TimelineRow): TimelineRow[] => (x.summary ? x.children.flatMap((id) => leaves(at.get(id)!)) : [x]);
  for (const x of [...out].reverse()) {
    if (x.summary) {
      // R4: R1 over every real task below (nested parents are not averaged again); the span from the children (R3)
      const r = rollupProgress(leaves(x).map((c) => ({ pct: c.pct, start: c.start, end: c.end })));
      const s = rollupProgress(x.children.map((id) => at.get(id)!).map((c) => ({ pct: null, start: c.start, end: c.end })));
      x.pct = r.pct;
      x.start = s.start ?? x.start;
      x.end = s.end ?? x.end;
      x.excluded = r.excluded;
      x.counted = r.counted;
    } else {
      x.pct = taskProgress(x.row.status, x.row.stage);
    }
    x.milestone = !x.summary && duration(x.start, x.end) === 0;
    if (x.milestone && x.pct !== null) x.pct = x.pct >= 100 ? 100 : 0;   // P4: a milestone is 0 or 100
    x.overdue = !!x.end && day(x.end) < day(today) && (x.pct ?? 0) < 100;   // P3
  }
  // predecessors as WBS codes of the siblings (1.1, 1.2 …)
  for (const x of out) {
    const sib = x.parent ? (kids.get(x.parent.task_id) ?? []) : [];
    x.after = (x.row.after ?? []).map((k) => {
      const s = sib.find((c) => c.item_key === k);
      return s ? codeOf.get(s.task_id) ?? k : k;
    });
  }
  return out;
}

/** The project's roll-up (the overview's 進捗 column has the same on the server): R1 over every real task (R4). */
export function projectProgress(rows: TimelineRow[]): Rollup {
  return rollupProgress(rows.filter((x) => !x.summary).map((x) => ({ pct: x.pct, start: x.start, end: x.end })));
}

/** Rows hidden because an ancestor is collapsed (L3). */
export function hiddenRows(rows: TimelineRow[], collapsed: Set<string>): Set<string> {
  const parentOf = new Map(rows.map((x) => [x.row.task_id, x.parent?.task_id ?? null]));
  const out = new Set<string>();
  for (const x of rows) {
    for (let p = parentOf.get(x.row.task_id); p; p = parentOf.get(p) ?? null) {
      if (collapsed.has(p)) { out.add(x.row.task_id); break; }
    }
  }
  return out;
}

/** The axis: from the Monday on or before the earliest date to the Sunday on or after the latest (and today). */
export function timelineWindow(rows: TimelineRow[], today: string): { from: string; days: number } {
  const all = rows.flatMap((r) => [r.start, r.end]).filter(Boolean).map((s) => day(s as string));
  const t = day(today);
  let lo = Math.min(t, ...all);
  let hi = Math.max(t, ...all);
  const dow = (x: number) => (new Date(x).getUTCDay() + 6) % 7;   // Monday = 0
  lo -= dow(lo) * DAY;
  hi += (6 - dow(hi)) * DAY;
  return { from: iso(lo), days: Math.round((hi - lo) / DAY) + 1 };
}

/** Left offset and width (in day columns) of a bar; the end day is included. */
export function barSpan(from: string, start: string | null, end: string | null): { left: number; width: number } | null {
  if (!start || !end) return null;
  const left = (day(start) - day(from)) / DAY;
  const width = (day(end) - day(start)) / DAY + 1;
  return width > 0 ? { left, width } : null;
}

export function weekend(from: string, i: number): boolean {
  const d = new Date(day(from) + i * DAY).getUTCDay();
  return d === 0 || d === 6;
}

// ------------------------------------------------------------------ vitals (H1)

export interface Vitals { decisions: number; stalled: number; wip: number; tokens7d: number }

/** Judgement waits (approval + final check + verification + acceptance), stalls, WIP, tokens — from the same reads. */
export function vitals(counts: InboxCounts | undefined, rows: OverviewRow[] | undefined): Vitals | null {
  if (!counts || !rows) return null;
  const k = counts.by_kind;
  const sig = counts.signals;   // N1: the same count as every badge (red = needs you, stopped = a plain stall)
  return {
    decisions: sig ? sig.home.red : (k.approval ?? 0) + (k.final_check ?? 0) + (k.verification ?? 0) + (k.acceptance ?? 0),
    stalled: sig ? sig.sections.stopped : k.stall ?? 0,
    wip: rows.reduce((n, r) => n + r.in_progress, 0),
    tokens7d: rows.reduce((n, r) => n + r.tokens_7d, 0),
  };
}

/** Day-over-day delta: '▲ 2' / '▼ 1' / '— 0'; null when there is no yesterday to compare with. */
export function delta(now: number, before: number | null | undefined): { text: string; dir: 'up' | 'down' | 'flat' } | null {
  if (before === null || before === undefined) return null;
  const d = now - before;
  return { text: `${d > 0 ? '▲' : d < 0 ? '▼' : '—'} ${Math.abs(d)}`, dir: d > 0 ? 'up' : d < 0 ? 'down' : 'flat' };
}

// ------------------------------------------------------------------ flow (M1)

/** Weekly throughput from daily counts (the last bucket may be partial: 「今週」). */
export function weekly(days: { date: string; done: number }[]): { label: string; done: number }[] {
  const out: { label: string; done: number }[] = [];
  for (let i = days.length; i > 0; i -= 7) {
    const chunk = days.slice(Math.max(0, i - 7), i);
    out.unshift({ label: chunk[0]?.date.slice(5).replace('-', '/') ?? '', done: chunk.reduce((n, d) => n + d.done, 0) });
  }
  return out;
}

/** Age in hours of each item in progress, oldest first. */
export function agingItems(rows: GanttRow[], now: number): { id: string; title: string; hours: number; status: string }[] {
  return rows.filter((r) => r.status === 'in_progress' && r.started_at)
    .map((r) => ({ id: r.task_id, title: r.title, status: r.status, hours: (now - Date.parse(r.started_at as string)) / 3_600_000 }))
    .sort((a, b) => b.hours - a.hours);
}

// ------------------------------------------------------------------ the number roll (parts shelf)

/** Whether a figure should roll: only on a change after the first value, never with reduced motion. */
export function shouldRoll(prev: number | null, next: number, reducedMotion: boolean): boolean {
  return !reducedMotion && prev !== null && prev !== next;
}
