/**
 * OAdev new UI — U14 conversation improvements (Kie 2026-11-29).
 */
import { avatarOf } from './u11';

export interface MentionNames {
  /** agent handles (agent_name) */
  agents: string[];
  /** agent_name → display name */
  agentLabels: Record<string, string>;
  /** email (lowercased) → display name */
  humans: Record<string, string>;
}

/**
 * U14-2: a mention is highlighted in the colour of the mentioned one's avatar (the same name → the same colour
 * as their posts), with white text: every avatar colour holds AA against white (≥ 5.08:1). @all keeps the
 * neutral look.
 */
export function mentionColorOf(names: MentionNames): (handle: string) => string | undefined {
  const agents = new Set(names.agents);
  return (handle: string) => {
    if (handle.toLowerCase() === 'all') return undefined;
    const person = names.humans[handle.toLowerCase()];
    if (person) return avatarOf(person, 'human').color;
    if (agents.has(handle)) return avatarOf(handle, 'agent').color;
    return undefined;
  };
}
