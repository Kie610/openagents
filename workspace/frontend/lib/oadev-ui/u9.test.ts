import { describe, expect, it } from 'vitest';
import type { InboxItem } from './client';
import { label } from './tasks';
import {
  afterChoices, appendItems, auditName, channelName, compactTokens, countTicks, formatDuration, formatUsd, groupStalls,
  hasCycle, isGeneratedName, periodLabel, principalName, rollup, splitOps,
} from './u9';

describe('U9 B-9 formats', () => {
  it('cycle time: minutes, then 2h 15m, then days', () => {
    expect(formatDuration(null)).toBe('—');
    expect(formatDuration(0.01)).toBe('1分');
    expect(formatDuration(0.75)).toBe('45分');
    expect(formatDuration(2.25)).toBe('2h 15m');
    expect(formatDuration(3)).toBe('3h');
    expect(formatDuration(76.8)).toBe('3.2日');
  });
  it('every figure carries its period', () => {
    expect(periodLabel({ from: '2026-11-15', to: '2026-11-28', days: 14 })).toBe('過去14日間（11/15–11/28）');
    expect(periodLabel(null)).toBe('');
  });
  it('tokens are compact, amounts are reported values or a dash', () => {
    expect(compactTokens(1_234_567)).toBe('1.2M');
    expect(compactTokens(85_000)).toBe('85K');
    expect(compactTokens(950)).toBe('950');
    expect(formatUsd(null)).toBe('—');
    expect(formatUsd(12.345)).toBe('$12.35');
    expect(formatUsd(0.0012)).toBe('$0.0012');
  });
  it('count axes take whole numbers only (C)', () => {
    expect(countTicks(1).ticks).toEqual([0, 1]);
    expect(countTicks(2).ticks).toEqual([0, 1, 2]);
    expect(countTicks(7).ticks.every((t) => Number.isInteger(t))).toBe(true);
    expect(countTicks(0).top).toBe(1);
  });
});

describe('U9 B-7 roll-up', () => {
  it('splits by stage in a fixed order; done-but-unverified is its own stage', () => {
    const r = rollup({ verified: 1, awaiting: 1 });
    expect(r.total).toBe(2);
    expect(r.text).toBe('完了 1 / 検証待ち 1（全2件）');
    expect(r.segments.map((s) => s.stage)).toEqual(['verified', 'awaiting', 'in_progress', 'accepted', 'todo']);
  });
  it('cancelled items are out of the bar and the total; nothing → no text', () => {
    expect(rollup({ cancelled: 2, todo: 1 }).total).toBe(1);
    expect(rollup(null).text).toBe('');
  });
});

describe('U9 B-6 predecessors', () => {
  it('finds cycles and offers only choices that keep the graph acyclic', () => {
    expect(hasCycle({ a: [], b: ['a'] })).toBe(false);
    expect(hasCycle({ a: ['b'], b: ['a'] })).toBe(true);
    expect(afterChoices({ a: [], b: ['a'], c: ['b'] }, 'a')).toEqual([]);          // a before b and c already
    expect(afterChoices({ a: [], b: ['a'], c: [] }, 'c').sort()).toEqual(['a', 'b']);
  });
  it('a template is added after the hand-written rows (empty rows give way)', () => {
    const out = appendItems([{ title: '手書き', member: 'm1', after: [] }, { title: '', member: '', after: [] }],
      [{ title: 'テンプレ', member: '', after: [] }]);
    expect(out.map((i) => i.title)).toEqual(['手書き', 'テンプレ']);
  });
});

describe('U9 A-3 / B-11 names', () => {
  it('a generated channel name is never a display name', () => {
    expect(isGeneratedName('channel-47fc6a0b')).toBe(true);
    expect(isGeneratedName('proj-brief')).toBe(false);
    expect(channelName({ title: null, name: 'channel-47fc6a0b' })).toBeNull();
    expect(channelName({ title: '全体', name: 'channel-47fc6a0b' })).toBe('全体');
    expect(channelName({ title: null, name: 'proj-brief' })).toBe('proj-brief');
  });
  it('principal labels read as names, without the kind prefix', () => {
    expect(principalName('human:mia@acme.test')).toBe('mia@acme.test');
    expect(principalName('human:mia@acme.test', new Map([['mia@acme.test', 'Mia']]))).toBe('Mia');
    expect(principalName('openagents:OAdev-codex')).toBe('OAdev-codex');
    expect(principalName('system:reminders')).toBe('システム');
  });
  it('audit actions are Japanese; unknown ones fall back to a generic phrase, never the raw key', () => {
    expect(auditName('task.complete')).toBe('タスクを完了報告');
    expect(auditName('task.final_check.approved')).toBe('最終確認を承認');
    expect(auditName('task.something_new')).toBe('タスクの操作');
    expect(auditName('zzz.unknown')).toBe('その他の操作');
  });
  it('a dynamic label never shows its raw key', () => {
    expect(label('status', 'planned')).toBe('計画中');
    expect(label('status', 'no_such_state')).toBe('（その他）');
  });
});

describe('U9 A-2 inbox', () => {
  const it0 = (id: string, kind: InboxItem['kind'], pid: string | null, where = 'P') => ({
    id, kind, stalled: kind === 'stall', ref: { project_id: pid }, summary: { what: id, where, who: null }, actions: [],
    occurred_at: null, waiting_since: null,
  }) as InboxItem;
  it('stall rows fold per project after the rest', () => {
    const rows = groupStalls([it0('s1', 'stall', 'p1', 'A'), it0('v', 'verification', 'p1'), it0('s2', 'stall', 'p2', 'B'), it0('s3', 'stall', 'p1', 'A')]);
    expect(rows.map((r) => (r.type === 'item' ? r.item.id : `${r.project}:${r.items.length}`))).toEqual(['v', 'A:2', 'B:1']);
  });
});

describe('U9 B-10 notices', () => {
  it('the operation examples fold under 「操作例」', () => {
    const { lead, ops } = splitOps('依頼しました。\n期待する流れ: …\n操作例（X-Agent-Name が必須）:\n- 受諾: curl …');
    expect(lead).toBe('依頼しました。\n期待する流れ: …');
    expect(ops?.startsWith('操作例')).toBe(true);
    expect(splitOps('ふつうの投稿').ops).toBeNull();
  });
});
