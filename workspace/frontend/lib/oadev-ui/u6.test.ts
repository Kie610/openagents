import { describe, expect, it } from 'vitest';
import { folderChain, type AssignmentRow, type SearchHit, type WfRun } from './client';
import { hasPanel, panelDocked } from './panel';
import { parseScreen, paths } from './routes';
import { assignmentRows, hitHref, PHASES, stepStates } from './u6';

const hit = (o: Partial<SearchHit>): SearchHit => ({ kind: 'doc', id: 'd1', title: 't', where: null, snippet: null, slug: null, updated_at: null, ...o });
const asg = (id: string, phase: string): AssignmentRow => ({
  id, phase, assignee: { member_id: 'm', kind: 'agent', ref: 'a' }, status: 'requested', note: null, decline_reason: null,
  requested_at: null, responded_at: null, started_at: null, completed_at: null, last_transition_at: null, stalled: false, actions: [],
});

describe('U6 routes and panels', () => {
  it('gives documents and knowledge their own URLs', () => {
    expect(paths.doc('w', 'p', 'd1')).toBe('/w/w/p/p/docs/d1');
    expect(paths.doc('w', 'p', 'd1', { tab: 'versions', v: '2' })).toBe('/w/w/p/p/docs/d1?tab=versions&v=2');
    expect(paths.doc('w', 'p', 'd1', { tab: 'body' })).toBe('/w/w/p/p/docs/d1');
    expect(paths.docs('w', 'p', { q: 'x', sel: 'd1' })).toBe('/w/w/p/p/docs?q=x&sel=d1');
    expect(paths.knowledge('w')).toBe('/w/w/knowledge');
    expect(paths.workflows('w', 'p', { tab: 'runs', sel: 'r1' })).toBe('/w/w/p/p/workflows?sel=r1');
    expect(parseScreen('/w/w/p/p/docs/d1')).toEqual({ kind: 'doc', ws: 'w', projectId: 'p', itemId: 'd1' });
    expect(parseScreen('/w/w/p/p/docs')?.kind).toBe('docs');
    expect(parseScreen('/w/w/knowledge')?.kind).toBe('knowledge');
    expect(parseScreen('/w/w/knowledge/k1')).toEqual({ kind: 'knowledgeEntry', ws: 'w', itemId: 'k1' });
  });

  it('opens the panel on lists only for a selection, and keeps it on a document (B2)', () => {
    for (const k of ['docs', 'knowledge', 'team', 'workflows'] as const) {
      expect(hasPanel(k, false)).toBe(false);
      expect(hasPanel(k, true)).toBe(true);
    }
    expect(panelDocked('doc', 1440, {})).toBe(true);
    expect(panelDocked('doc', 1000, {})).toBe(false);
    expect(hasPanel('knowledgeEntry', true)).toBe(false);
  });
});

describe('U6 search hits', () => {
  it('opens knowledge workspace-wide and documents in their project', () => {
    expect(hitHref('w', hit({ kind: 'knowledge', id: 'k1' }))).toBe('/w/w/knowledge/k1');
    expect(hitHref('w', hit({ project_id: 'p1' }))).toBe('/w/w/p/p1/docs/d1');
    expect(hitHref('w', hit({ shared: true, project_id: null }), 'p2')).toBe('/w/w/p/p2/docs/d1');   // shared: where the search came from
    expect(hitHref('w', hit({ shared: true, project_id: null }))).toBeNull();
  });
});

describe('U6 knowledge folders', () => {
  it('creates parents first, and nothing for no folder', () => {
    expect(folderChain('a/b/c')).toEqual(['a', 'a/b', 'a/b/c']);
    expect(folderChain(' u6 ')).toEqual(['u6']);
    expect(folderChain('')).toEqual([]);
    expect(folderChain(undefined)).toEqual([]);
  });
});

describe('U6 team and workflows', () => {
  it('lists every phase; an empty phase is one unassigned row', () => {
    const rows = assignmentRows(PHASES, [asg('a1', 'design'), asg('a2', 'design'), asg('a3', 'legacy')]);
    expect(rows.map((r) => [r.phase, r.a?.id ?? null])).toEqual([
      ['research', null], ['hearing', null], ['design', 'a1'], ['design', 'a2'], ['implementation', null], ['test', null], ['legacy', 'a3'],
    ]);
  });

  it('builds the step strip from the latest attempt of each step', () => {
    const run = {
      id: 'r', current_step: 'test', status: 'waiting_approval',
      steps: [
        { key: 'impl', phase: 'implementation', title: '実装', state: { status: 'done' } },
        { key: 'test', phase: 'test', requires_approval: true, state: { status: 'waiting_approval' } },
        { key: 'doc', phase: 'design', state: null },
      ],
    } as unknown as WfRun;
    expect(stepStates(run)).toEqual([
      { key: 'impl', title: '実装', approval: false, state: 'done' },
      { key: 'test', title: 'test', approval: true, state: 'now' },
      { key: 'doc', title: 'doc', approval: false, state: 'later' },
    ]);
  });
});
