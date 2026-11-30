import { describe, expect, it } from 'vitest';
import { placeCards, stages } from './tasks';
import type { TaskDetail, TaskRow } from './client';

// Kie 2026-12-01 (design case B): the board and the stage strip follow the server's work_state
const row = (id: string, status: string, extra: Partial<TaskRow> = {}): TaskRow => ({
  id, project_id: 'p', title: id, status, note: null, channel: null, assignee: null, requested_at: null, started_at: null,
  completed_at: null, last_transition_at: null, stalled: false, requested_by: null, ...extra,
});

describe('work_state on the board', () => {
  it('puts work waiting for an approval or a verification in 完了報告 on every board, not in 完了', () => {
    const cards = placeCards([
      row('gate', 'done', { work_state: 'awaiting_approval' }),
      row('sub', 'done', { work_state: 'awaiting_verification' }),
      row('back', 'done', { work_state: 'returned' }),
      row('fin', 'done', { work_state: 'done' }),
      row('plain', 'in_progress', { work_state: 'in_progress' }),
    ]);
    expect(cards.map((c) => c.column)).toEqual(['submitted', 'submitted', 'done', 'done', 'in_progress']);
  });
  it('shows an approval stage, current while the gate waits', () => {
    const t = row('t', 'done', { work_state: 'awaiting_approval' });
    const d = { task: t, parent: null, children: null, item: null, gate: { run_id: 'r', step_key: 'review', approval_id: 'a' },
      channel: null, actions: [], blocked: [], next: null } as TaskDetail;
    const s = stages(d);
    expect(s.map((x) => x.key)).toEqual(['requested', 'accepted', 'in_progress', 'reported', 'approval']);
    expect(s.find((x) => x.state === 'current')?.key).toBe('approval');
  });
});
