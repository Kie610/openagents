/**
 * OAdev new UI — task logic of U1 kept free of React (tested in oadev-ui.test.ts).
 *
 * The read API's `actions` / `blocked` / `next` are the source of truth; this
 * module only orders and labels them, places cards in columns and builds the
 * stage strip and WBS rows.
 */
import { jaJP, type OtKey } from './i18n';
import { formatSpan } from './format';
import type { TaskAction, TaskDetail, TaskRow } from './client';

/** A label for a dynamic key (status / action / reason), falling back to a generic word (never the raw key). */
export function label(prefix: 'status' | 'action' | 'reason' | 'board.col' | 'stage' | 'chat.rule' | 'plan' | 'verify', key: string): string {
  const k = `${prefix}.${key}` as OtKey;
  // U9 B-11: an unknown key never reaches the screen raw
  return (jaJP as Record<string, string>)[k] ?? (jaJP as Record<string, string>)['label.unknown'];
}

export function age(iso: string | null | undefined, now: number = Date.now()): string {
  if (!iso) return '';
  const t = Date.parse(iso);
  return Number.isNaN(t) ? '' : formatSpan(now - t);
}

// ---------------------------------------------------------------- actions

/** Which action is the one main button (spec §5): finishing work first, then judging, then picking up. */
const PRIORITY = ['complete', 'verify', 'final_check', 'approve_final', 'approve_plan', 'confirm_plan', 'approve_gate', 'approve',
  'accept', 'start', 'reopen', 'rerequest'];

export function splitActions(actions: TaskAction[]): { primary: TaskAction | null; rest: TaskAction[] } {
  const ranked = [...actions].sort((a, b) => rank(a.name) - rank(b.name));
  const primary = ranked.find((a) => PRIORITY.includes(a.name)) ?? null;
  return { primary, rest: ranked.filter((a) => a !== primary) };
}

function rank(name: string): number {
  const i = PRIORITY.indexOf(name);
  return i < 0 ? PRIORITY.length + 1 : i;
}

/** Actions whose dialog needs a reason (returns, refusals) or a result choice. */
export function dialogFor(name: string): 'none' | 'reason' | 'judge' | 'note' | 'report' {
  if (name === 'complete') return 'report';   // U23: a completion report is written (closing out a checked parent is not)
  if (name === 'decline' || name === 'reject_gate' || name === 'close' || name === 'reject') return 'reason';
  if (name === 'approve') return 'note';   // an upstream approval from the inbox
  if (name === 'verify' || name === 'final_check') return 'judge';
  if (name.startsWith('approve_')) return 'note';
  return 'none';
}

// ---------------------------------------------------------------- kanban

export const COLUMNS = ['requested', 'accepted', 'in_progress', 'submitted', 'done'] as const;
export type Column = (typeof COLUMNS)[number];

export interface Card { task: TaskRow; column: Column | 'declined'; itemStatus?: string }

/** Parent board: tasks by status. Child board: the decomposition's items decide "submitted" / "done". */
export function placeCards(tasks: TaskRow[], itemStatus?: Map<string, string>): Card[] {
  return tasks.map((t) => {
    const it = itemStatus?.get(t.id);
    let column: Card['column'];
    if (t.status === 'declined') column = 'declined';
    // Kie 2026-12-01: the server says whether the work is finished — waiting for an approval or a verification
    // goes to 完了報告 (on every board), not to 完了
    else if (t.work_state === 'awaiting_approval' || t.work_state === 'awaiting_verification') column = 'submitted';
    else if (t.work_state === 'done' || t.work_state === 'returned') column = 'done';
    else if (it === 'submitted') column = 'submitted';
    else if (it === 'accepted' || it === 'cancelled') column = 'done';   // verified, or dropped from the plan
    else if (t.status === 'done') column = it ? 'submitted' : 'done';
    else column = (COLUMNS as readonly string[]).includes(t.status) ? (t.status as Column) : 'requested';
    return { task: t, column, itemStatus: it };
  });
}

// ---------------------------------------------------------------- stage strip

export type StageState = 'done' | 'current' | 'todo';
export interface Stage { key: 'requested' | 'accepted' | 'in_progress' | 'reported' | 'approval' | 'verify' | 'final'; state: StageState }

export function stages(d: TaskDetail): Stage[] {
  const t = d.task;
  const keys: Stage['key'][] = ['requested', 'accepted', 'in_progress', 'reported'];
  const gated = !!d.gate || t.work_state === 'awaiting_approval';
  if (gated) keys.push('approval');                     // Kie 2026-12-01: a workflow step's gate after the report
  if (d.item) keys.push('verify');                      // a sub-task's report is verified by the parent's assignee
  if (d.children && d.children.final_check !== 'none') keys.push('final');
  let at: number;
  if (t.status === 'requested' || t.status === 'declined') at = 0;
  else if (t.status === 'accepted') at = 1;
  else if (t.status === 'in_progress') at = d.children && d.children.final_status === 'pending' && (d.next?.action === 'final_check' || d.next?.action === 'approve_final') ? keys.indexOf('final') : 2;
  else {
    // done
    if (t.work_state === 'awaiting_approval') at = keys.indexOf('approval');
    else if (d.item && d.item.status === 'submitted') at = keys.indexOf('verify');
    else at = keys.length;                              // everything passed
  }
  return keys.map((key, i) => ({ key, state: i < at ? 'done' : i === at ? 'current' : 'todo' }));
}

/** The inbox keys (spec U2 §1): what "a" (accept / approve) and "r" (return / reject) open for one row. */
export function keyActions(actions: TaskAction[], approvalId?: string | null): { yes: TaskAction | null; no: TaskAction | null } {
  const yes = splitActions(actions).primary;
  const by = (n: string) => actions.find((a) => a.name === n) ?? null;
  let no = by('verify') ?? by('final_check') ?? by('reject_gate') ?? by('reject') ?? by('decline');
  if (!no && approvalId && actions.some((a) => a.name.startsWith('approve'))) {
    no = { name: 'reject', method: 'POST', path: `/v1/approvals/${approvalId}/reject`, needs: ['note'] };
  }
  return { yes, no };
}

/** A column's WIP: "3 / 4", over the limit in red; "3 / —" when the project has no limit for it. */
export function wipState(count: number, limit?: number | null): { text: string; over: boolean } {
  return limit ? { text: `${count} / ${limit}`, over: count > limit } : { text: `${count} / —`, over: false };
}
