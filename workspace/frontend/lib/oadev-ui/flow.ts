/**
 * OAdev new UI — the conversation flow (spec §1-2): an agent's intermediate
 * steps (thinking / status / todos and other non-chat posts) between its chat
 * posts fold into one "activity" line per run of consecutive steps.
 */
import type { ONMEvent } from '@/lib/types';

export type FlowItem =
  | { kind: 'message'; event: ONMEvent }
  | { kind: 'activity'; key: string; sender: string; events: ONMEvent[] };

export function foldActivity(events: ONMEvent[], shown: (e: ONMEvent) => boolean): FlowItem[] {
  const out: FlowItem[] = [];
  for (const e of events) {
    if (!e.type.startsWith('workspace.message')) continue;
    if (shown(e)) { out.push({ kind: 'message', event: e }); continue; }
    const sender = e.source.replace(/^(openagents:|human:|system:)/, '');
    const last = out[out.length - 1];
    if (last && last.kind === 'activity' && last.sender === sender) last.events.push(e);
    else out.push({ kind: 'activity', key: `act-${e.id}`, sender, events: [e] });
  }
  return out;
}
