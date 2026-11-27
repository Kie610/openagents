import { describe, expect, it } from 'vitest';
import { dialogFor, keyActions, splitActions } from './tasks';
import { panelDocked } from './panel';
import { parseScreen, paths } from './routes';
import { routeEvent } from './realtime';
import type { TaskAction } from './client';

const act = (name: string, path = `/projects/p/tasks/t/${name}`): TaskAction => ({ name, method: 'POST', path, needs: [] });

describe('inbox keys', () => {
  it('a = the main action, r = the returning one', () => {
    expect(keyActions([act('verify')]).yes?.name).toBe('verify');
    expect(keyActions([act('verify')]).no?.name).toBe('verify');          // opened with "returned" preset
    expect(keyActions([act('accept'), act('decline')]).no?.name).toBe('decline');
    const gate = keyActions([act('approve_gate'), act('reject_gate')]);
    expect([gate.yes?.name, gate.no?.name]).toEqual(['approve_gate', 'reject_gate']);
    const fin = keyActions([act('approve_final', '/v1/approvals/ap1/approve')], 'ap1');
    expect(fin.yes?.name).toBe('approve_final');
    expect(fin.no).toEqual({ name: 'reject', method: 'POST', path: '/v1/approvals/ap1/reject', needs: ['note'] });
    expect(keyActions([], null)).toEqual({ yes: null, no: null });
  });
  it('an upstream approval: approve with a note, reject with a reason', () => {
    expect(dialogFor('approve')).toBe('note');
    expect(dialogFor('reject')).toBe('reason');
    expect(splitActions([act('reject'), act('approve')]).primary?.name).toBe('approve');
  });
});

describe('inbox panel and stream', () => {
  it('opens the preview only for a selected row', () => {
    expect(parseScreen(paths.inbox('w'))).toEqual({ kind: 'inbox', ws: 'w' });
    expect(panelDocked('inbox', 1440, {}, false)).toBe(false);
    expect(panelDocked('inbox', 1440, {}, true)).toBe(true);
  });
  it('a person notification refreshes the inbox', () => {
    expect(routeEvent({ type: 'workspace.notification.created' })).toEqual({ type: 'inbox' });
  });
});

import { wipState } from './tasks';

describe('WIP in the column head (U3)', () => {
  it('shows count / limit, red only above the limit', () => {
    expect(wipState(3, 4)).toEqual({ text: '3 / 4', over: false });
    expect(wipState(5, 4)).toEqual({ text: '5 / 4', over: true });
    expect(wipState(2, undefined)).toEqual({ text: '2 / —', over: false });
  });
});
