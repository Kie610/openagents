/**
 * OAdev new UI — U9 helpers, free of React (tested).
 *
 * Display formats follow the conventions chosen in the U9 spec §B-7 (flow metrics:
 * adaptive duration units, a period on every figure, integer count axes; WBS:
 * a stage-segmented roll-up where done-but-unverified is never green).
 */
import type { InboxItem, Period } from './client';
import { jaJP, ot, type OtKey } from './i18n';

// ------------------------------------------------------------------ durations, periods, numbers

/** Hours → 「45分」 under an hour, 「2h 15m」 under a day, 「3.2日」 beyond (Kie, B-9). */
export function formatDuration(hours: number | null | undefined): string {
  if (hours === null || hours === undefined || !Number.isFinite(hours)) return '—';
  const min = Math.round(hours * 60);
  if (min < 60) return ot('dur.min', { n: Math.max(min, hours > 0 ? 1 : 0) });
  if (hours < 24) {
    const h = Math.floor(min / 60);
    const m = min - h * 60;
    return m ? `${h}h ${m}m` : `${h}h`;
  }
  return ot('dur.day', { n: (Math.round((hours / 24) * 10) / 10).toString() });
}

function md(iso: string): string {
  const [, m, d] = iso.slice(0, 10).split('-');
  return `${Number(m)}/${Number(d)}`;
}

/** 「過去14日間（11/15–11/28）」 — every figure carries its period (B-9). */
export function periodLabel(p: Period | null | undefined): string {
  if (!p) return '';
  return ot('period.label', { days: p.days, from: md(p.from), to: md(p.to) });
}

/** 1234567 → 1.2M, 85000 → 85K, 950 → 950. */
export function compactTokens(n: number): string {
  if (!Number.isFinite(n)) return '—';
  const a = Math.abs(n);
  if (a >= 1e6) return `${(Math.round((n / 1e6) * 10) / 10).toString()}M`;
  if (a >= 1e3) return `${Math.round(n / 1e3)}K`;
  return String(n);
}

/** Reported amounts only; none reported → 「—」 (never $0). */
export function formatUsd(v: number | null | undefined): string {
  if (v === null || v === undefined) return '—';
  return v > 0 && v < 0.01 ? `$${v.toFixed(4)}` : `$${v.toFixed(2)}`;
}

/** Integer ticks for count axes (C: no 0.5 / 1.5). */
export function countTicks(max: number): { top: number; ticks: number[] } {
  const m = Math.max(1, Math.ceil(max));
  const step = m <= 5 ? 1 : m <= 10 ? 2 : Math.ceil(m / 5 / 5) * 5;
  const top = Math.ceil(m / step) * step;
  const ticks: number[] = [];
  for (let v = 0; v <= top; v += step) ticks.push(v);
  return { top, ticks };
}

// ------------------------------------------------------------------ WBS roll-up (B-7)

export const STAGES = ['verified', 'awaiting', 'in_progress', 'accepted', 'todo'] as const;
export type Stage = (typeof STAGES)[number] | 'cancelled';

/** Segments in a fixed order (cancelled is left out of the bar and the total) and the text label. */
export function rollup(stages: Partial<Record<string, number>> | null | undefined): {
  segments: { stage: Stage; count: number }[]; total: number; text: string;
} {
  const s = stages ?? {};
  const segments = STAGES.map((stage) => ({ stage, count: s[stage] ?? 0 }));
  const total = segments.reduce((n, x) => n + x.count, 0);
  const parts = segments.filter((x) => x.count > 0).map((x) => `${ot(`stage2.${x.stage}` as OtKey)} ${x.count}`);
  const text = total ? `${parts.join(' / ')}（${ot('stage2.total', { n: total })}）` : '';
  return { segments, total, text };
}

// ------------------------------------------------------------------ decomposition (B-6)

/** Does adding `from → after` edges make a cycle? graph: key → predecessor keys. */
export function hasCycle(graph: Record<string, string[]>): boolean {
  const state: Record<string, 1 | 2> = {};
  const visit = (k: string): boolean => {
    if (state[k] === 1) return true;
    if (state[k] === 2) return false;
    state[k] = 1;
    for (const p of graph[k] ?? []) if (p in graph && visit(p)) return true;
    state[k] = 2;
    return false;
  };
  return Object.keys(graph).some((k) => visit(k));
}

/** The predecessors an item may pick: any other item whose choice would not close a cycle. */
export function afterChoices(graph: Record<string, string[]>, key: string): string[] {
  return Object.keys(graph).filter((k) => k !== key && !hasCycle({ ...graph, [key]: [...(graph[key] ?? []).filter((x) => x !== k), k] }));
}

export interface DraftItem { title: string; member: string; after: string[] }
/** Template load is additive (B-6): hand-written items stay, empty rows are replaced. */
export function appendItems(existing: DraftItem[], incoming: DraftItem[]): DraftItem[] {
  const kept = existing.filter((i) => i.title.trim() || i.member);
  return [...kept, ...incoming];
}

// ------------------------------------------------------------------ names (A-3, B-11)

/** Names the platform generates (channel-1a2b3c4d, uuid-ish) are never shown as names. */
export function isGeneratedName(name: string | null | undefined): boolean {
  if (!name) return true;
  return /^(channel|thread|task)-[0-9a-f]{6,}$/i.test(name) || /^[0-9a-f]{8}-[0-9a-f]{4}-/i.test(name);
}

/** The display name of a channel, or null while only a generated name is known (show a skeleton). */
export function channelName(ch: { title?: string | null; name?: string | null } | null | undefined): string | null {
  if (ch?.title) return ch.title;
  if (ch?.name && !isGeneratedName(ch.name)) return ch.name;
  return null;
}

/** 'human:a@b' / 'openagents:x' / 'system:reminders' → a readable name; display names win when known. */
export function principalName(label: string | null | undefined, names?: Map<string, string>): string {
  if (!label) return '—';
  const known = names?.get(label);
  if (known) return known;
  const [kind, ...rest] = label.split(':');
  const ref = rest.join(':');
  if (kind === 'human') return names?.get(ref) ?? ref;
  if (kind === 'openagents') return ref;
  if (kind === 'system') return ot('actor.system');
  if (label === 'machine') return ot('actor.machine');
  return label;
}

/** The Japanese name of an audit action; unknown ones fall back to a generic phrase, never the raw key. */
export function auditName(action: string): string {
  const dict = jaJP as Record<string, string>;
  const k = `audit.${action.replace(/.hold_.*/, '.hold')}`;
  if (dict[k]) return dict[k];
  const g = dict[`audit.kind.${action.split('.')[0]}`];
  return g ? ot('audit.generic', { what: g }) : ot('audit.other');
}

// ------------------------------------------------------------------ inbox (A-2)

export type InboxRow = { type: 'item'; item: InboxItem } | { type: 'stalls'; project: string; key: string; items: InboxItem[] };

/** Stall rows are folded per project, after everything else (the server's fixed order is kept). */
export function groupStalls(items: InboxItem[]): InboxRow[] {
  const out: InboxRow[] = [];
  const groups = new Map<string, InboxRow & { type: 'stalls' }>();
  for (const it of items) {
    if (it.kind !== 'stall') { out.push({ type: 'item', item: it }); continue; }
    const key = it.ref.project_id ?? '-';
    let g = groups.get(key);
    if (!g) {
      g = { type: 'stalls', project: it.summary.where ?? '', key, items: [] };
      groups.set(key, g);
    }
    g.items.push(it);
  }
  return [...out, ...groups.values()];
}

// ------------------------------------------------------------------ notices (B-10)

/** A system notice's operation examples (after 「操作例」) are folded in the conversation. */
export function splitOps(content: string): { lead: string; ops: string | null } {
  const i = content.search(/\n操作例[（(:：]/);
  if (i < 0) return { lead: content, ops: null };
  return { lead: content.slice(0, i), ops: content.slice(i + 1) };
}
