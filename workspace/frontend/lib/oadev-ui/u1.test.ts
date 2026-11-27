import { describe, expect, it } from 'vitest';
import { dialogFor, label, placeCards, splitActions, stages } from './tasks';
import { foldActivity } from './flow';
import { parseScreen, paths } from './routes';
import { hasPanel, panelDocked } from './panel';
import type { TaskAction, TaskDetail, TaskRow } from './client';
import type { ONMEvent } from '@/lib/types';

const act = (name: string): TaskAction => ({ name, method: 'POST', path: `/projects/p/tasks/t/${name}`, needs: [] });
const row = (id: string, status: string, extra: Partial<TaskRow> = {}): TaskRow => ({
  id, project_id: 'p', title: id, status, note: null, channel: null, assignee: null, requested_at: null, started_at: null,
  completed_at: null, last_transition_at: null, stalled: false, requested_by: null, ...extra,
});
const detail = (status: string, extra: Partial<TaskDetail> = {}): TaskDetail => ({
  task: row('t', status), parent: null, children: null, item: null, gate: null, channel: null,
  actions: [], blocked: [], next: null, ...extra,
});

describe('actions: one main button from what the API listed', () => {
  it('ranks finishing work over picking up, and keeps the rest', () => {
    const r = splitActions([act('decline'), act('accept'), act('delete')]);
    expect(r.primary?.name).toBe('accept');
    expect(r.rest.map((a) => a.name)).toEqual(['decline', 'delete']);
    expect(splitActions([act('start'), act('complete')]).primary?.name).toBe('complete');
    expect(splitActions([act('delete')]).primary).toBeNull();      // nothing in the flow: no main button
  });
  it('knows which actions need a dialog', () => {
    expect(dialogFor('decline')).toBe('reason');
    expect(dialogFor('verify')).toBe('judge');
    expect(dialogFor('final_check')).toBe('judge');
    expect(dialogFor('approve_gate')).toBe('note');
    expect(dialogFor('accept')).toBe('none');
  });
  it('labels from the dictionary, falling back to a generic word (U9 B-11: never the raw key)', () => {
    expect(label('reason', 'self_verification')).toBe('自分の作業は自分で検証できません');
    expect(label('action', 'complete')).toBe('完了報告する');
    expect(label('reason', 'something_new')).toBe('（その他）');
    expect(label('verify', 'accepted')).toBe('受け取り');
    expect(label('plan', 'confirmed')).toBe('確認済み');
  });
});

describe('kanban columns', () => {
  it('places parent tasks by status and children by their item', () => {
    const cards = placeCards([row('a', 'requested'), row('b', 'in_progress'), row('c', 'declined'), row('d', 'done')]);
    expect(cards.map((c) => c.column)).toEqual(['requested', 'in_progress', 'declined', 'done']);
    const items = new Map([['x', 'submitted'], ['y', 'accepted'], ['z', 'active']]);
    const kids = placeCards([row('x', 'done'), row('y', 'done'), row('z', 'accepted')], items);
    expect(kids.map((c) => c.column)).toEqual(['submitted', 'done', 'accepted']);
  });
});

describe('stage strip', () => {
  it('marks the current stage and hides verification/final check when they do not apply', () => {
    expect(stages(detail('requested')).map((s) => `${s.key}:${s.state}`))
      .toEqual(['requested:current', 'accepted:todo', 'in_progress:todo', 'reported:todo']);
    const sub = detail('done', { item: { decomposition_id: 'd', key: 'a', status: 'submitted', attempt: 1 } });
    expect(stages(sub).find((s) => s.state === 'current')?.key).toBe('verify');
    const parent = detail('in_progress', {
      children: { decomposition_id: 'd', version: 1, status: 'confirmed', confirmation: 'agent', final_check: 'person', final_status: 'pending', count: 1, by_status: {}, items: [] },
      next: { actor: 'person', action: 'final_check', waiting_since: null },
    });
    expect(stages(parent).find((s) => s.state === 'current')?.key).toBe('final');
    expect(stages(detail('done')).every((s) => s.state === 'done')).toBe(true);
  });
});

const ev = (id: string, source: string, messageType = 'chat'): ONMEvent =>
  ({ id, type: 'workspace.message.posted', source, target: 'channel/c', payload: { content: id, message_type: messageType }, metadata: {}, timestamp: 1, visibility: 'channel' });

describe('activity folding', () => {
  it('folds an agent run of intermediate steps into one line, per sender', () => {
    const shown = (e: ONMEvent) => ((e.payload || {}) as { message_type?: string }).message_type === 'chat';
    const items = foldActivity([
      ev('1', 'human:kie@x'), ev('2', 'openagents:a', 'thinking'), ev('3', 'openagents:a', 'status'),
      ev('4', 'openagents:b', 'status'), ev('5', 'openagents:a'),
    ], shown);
    expect(items.map((i) => i.kind === 'activity' ? `act:${i.sender}:${i.events.length}` : `msg:${i.event.id}`))
      .toEqual(['msg:1', 'act:a:2', 'act:b:1', 'msg:5']);
  });
});

describe('U1 URLs and the board panel', () => {
  it('round-trips the task screens', () => {
    expect(parseScreen(paths.task('w', 'p', 't'))).toEqual({ kind: 'task', ws: 'w', projectId: 'p', taskId: 't' });
    expect(paths.task('w', 'p', 't', 'audit')).toBe('/w/w/p/p/tasks/t?tab=audit');
    expect(paths.tasks('w', 'p', { view: 'wbs', parent: 'x', sel: 'y' })).toBe('/w/w/p/p/tasks?view=wbs&parent=x&sel=y');
    expect(parseScreen('/w/w/p/p/tasks')).toEqual({ kind: 'tasks', ws: 'w', projectId: 'p' });
  });
  it('opens the panel on a board only with a selection; task detail opens by default', () => {
    expect(hasPanel('tasks')).toBe(false);
    expect(panelDocked('tasks', 1440, {}, true)).toBe(true);
    expect(panelDocked('tasks', 1440, {}, false)).toBe(false);
    expect(panelDocked('task', 1440, {})).toBe(true);
    expect(panelDocked('task', 1100, {})).toBe(false);
  });
});
