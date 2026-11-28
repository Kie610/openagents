/**
 * OAdev new UI — U15 conversation improvements (Kie 2026-11-29).
 */
import type { ONMEvent } from '../types';

/** A title from the post: its first line, at most 60 characters (as the server does when none is given). */
export function titleFrom(content: string): string {
  const line = (content || '').split('\n').map((l) => l.replace(/^[>#\s]+/, '').trim()).find(Boolean) || '';
  return line.slice(0, 60);
}

/** Who to name in a thread's first message: the root post's author as a mention handle (agent name or e-mail). */
export function authorHandle(root: Pick<ONMEvent, 'source'> | null | undefined): string | null {
  if (!root) return null;
  if (root.source.startsWith('openagents:')) return root.source.slice('openagents:'.length) || null;
  if (root.source.startsWith('human:')) return root.source.slice('human:'.length) || null;
  return null;
}

