/**
 * U23 (Kie 2026-11-29): people move tasks on the screen.
 *
 * Case A (Kie): accept / start / complete stay the assignee's own; an owner / admin may take a task over
 * (「自分が引き受ける」: it becomes theirs and accepted). A completion report is written in a dialog; it is kept
 * in the audit trail and posted in the task's channel.
 */

/** The one quick step a card offers to its assignee; a step that needs input (complete) opens the panel instead. */
export type CardStep = { kind: 'run'; action: 'accept' | 'start' } | { kind: 'open'; action: 'complete' } | null;

export function cardStep(actions: readonly string[] | undefined): CardStep {
  const a = actions ?? [];
  if (a.includes('accept')) return { kind: 'run', action: 'accept' };
  if (a.includes('start')) return { kind: 'run', action: 'start' };
  if (a.includes('complete')) return { kind: 'open', action: 'complete' };
  return null;
}

/** The actor in `next` is a person / agent label, not one of the role words the server uses. */
const ROLE_ACTORS = new Set(['approver', 'parent_assignee', 'owner', 'person', 'requester', 'sub_tasks']);

/** 「担当（X）が受諾するのを待っています」: whose turn it is, for a step only the assignee may take. */
export function waitingKey(next: { actor?: string | null; action?: string } | null | undefined): { who: string; action: 'accept' | 'start' | 'complete' } | null {
  const who = next?.actor;
  const action = next?.action;
  if (!who || ROLE_ACTORS.has(who) || (action !== 'accept' && action !== 'start' && action !== 'complete')) return null;
  return { who, action };
}
