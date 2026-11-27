/**
 * OAdev new UI — U6 helpers free of React (tested): where a search hit opens,
 * the assignment table's rows, a workflow run's step strip.
 */
import type { AssignmentRow, SearchHit, WfRun } from './client';
import { paths } from './routes';

export const PHASES = ['research', 'hearing', 'design', 'implementation', 'test'] as const;

/** Where a search hit opens. Knowledge is workspace-wide; documents open inside their project. */
export function hitHref(ws: string, h: SearchHit, pid?: string): string | null {
  if (h.kind === 'knowledge') return paths.knowledgeEntry(ws, h.id);
  const p = h.project_id || pid;     // a shared document opens under the project the search came from
  return p ? paths.doc(ws, p, h.id) : null;
}

/** One row per phase in order (the API keeps one assignment per phase); a phase nobody holds is an "unassigned" row. */
export function assignmentRows(phases: readonly string[], list: AssignmentRow[]): { phase: string; a: AssignmentRow | null }[] {
  const out: { phase: string; a: AssignmentRow | null }[] = [];
  for (const p of phases) {
    const mine = list.filter((a) => a.phase === p);
    if (mine.length === 0) out.push({ phase: p, a: null });
    for (const a of mine) out.push({ phase: p, a });
  }
  for (const a of list) if (!phases.includes(a.phase)) out.push({ phase: a.phase, a });
  return out;
}

/** The step strip: done / now / later / returned / skipped, in the run's own order. */
export function stepStates(run: WfRun): { key: string; title: string; approval: boolean; state: 'done' | 'now' | 'later' | 'returned' | 'skipped' | 'aborted' }[] {
  return (run.steps ?? []).map((s) => {
    const st = s.state?.status;
    const state = st === 'done' ? 'done' : st === 'skipped' ? 'skipped' : st === 'returned' ? 'returned' : st === 'aborted' ? 'aborted'
      : st === 'active' || st === 'waiting_approval' || s.key === run.current_step ? 'now' : 'later';
    return { key: s.key, title: s.title || s.key, approval: !!s.requires_approval, state };
  });
}

