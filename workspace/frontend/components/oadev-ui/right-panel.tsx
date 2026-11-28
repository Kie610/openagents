'use client';

/**
 * Right panel (B2). Conversation: the channel, its agents (working ones can be
 * stopped), its threads. Task detail: the task panel. Board: the selected card.
 */
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { useState } from 'react';
import { toast } from 'sonner';
import { MessageSquareText } from 'lucide-react';
import { isShownMessage, sidebarChannels, stopAgent } from '@/lib/oadev-ui/client';
import { ot } from '@/lib/oadev-ui/i18n';
import { paths, type Screen } from '@/lib/oadev-ui/routes';
import { useConversation, useDiscover, useSidebar } from './queries';
import { ChannelName } from './skel';
import { TaskPanel } from './task-detail';
import { InboxPreview } from './inbox';
import { IssuePreview } from './issues';
import { CrossPanel } from './cross';
import { DocPanel, KnowledgePanel } from './docs';
import { AssignmentPanel } from './team';
import { RunPanel } from './workflows';
import { AgentPanel } from './agents';
import { errorText } from './task-actions';

/** An agent counts as working while its intermediate steps keep arriving (last 3 minutes). */
const WORKING_MS = 3 * 60_000;

function Agents({ channel, participants }: { channel: string; participants: string[] }) {
  const [stopped, setStopped] = useState<Set<string>>(new Set());
  const events = useConversation(channel).data?.events ?? [];   // the same query as the center: live
  const now = Date.now();
  const working = new Set(events.filter((e) => !isShownMessage(e) && e.source.startsWith('openagents:') && now - e.timestamp < WORKING_MS)
    .map((e) => e.source.slice('openagents:'.length)));
  return (
    <ul>
      {participants.map((p) => {
        const name = p.replace(/^openagents:/, '');
        const busy = working.has(name) && !stopped.has(name);
        return (
          <li key={p} className="oaui-item static" data-agent={name}>
            <span className="oaui-ellipsis">{name}</span>
            {busy && <span className="oaui-chip">{ot('panel.working')}</span>}
            {busy && (
              <button className="oaui-btn ghost small" data-stop={name} onClick={async () => {
                try { await stopAgent(name); setStopped((s) => new Set(s).add(name)); toast.success(ot('panel.stopSent')); }
                catch (e) { toast.error(ot('dialog.failed', { why: errorText(e) })); }
              }}>{ot('panel.stop')}</button>
            )}
          </li>
        );
      })}
    </ul>
  );
}

export function RightPanel({ screen }: { screen: Screen }) {
  const disc = useDiscover();
  const side = useSidebar(screen.projectId);
  const params = useSearchParams();
  if (screen.kind === 'task' && screen.projectId && screen.taskId) return <TaskPanel pid={screen.projectId} tid={screen.taskId} />;
  const sel = params.get('sel');
  if (screen.kind === 'tasks' && screen.projectId && sel) return <TaskPanel pid={screen.projectId} tid={sel} />;
  if (screen.kind === 'inbox') return <InboxPreview />;
  if (screen.kind === 'cross' || screen.kind === 'home') return <CrossPanel />;
  if (screen.kind === 'doc' && screen.projectId && screen.itemId) return <DocPanel pid={screen.projectId} doc={screen.itemId} />;
  if (screen.kind === 'docs' && screen.projectId && sel) return <DocPanel pid={screen.projectId} doc={sel} />;
  if (screen.kind === 'knowledge') return <KnowledgePanel />;
  if (screen.kind === 'agents') return <AgentPanel />;
  if (screen.kind === 'team' && screen.projectId) return <AssignmentPanel pid={screen.projectId} />;
  if (screen.kind === 'workflows' && screen.projectId && sel) return <RunPanel pid={screen.projectId} />;
  if (screen.kind === 'issues' && screen.projectId) return <IssuePreview pid={screen.projectId} />;
  if (screen.kind !== 'conversation' || !screen.channel) return null;
  const ch = disc.data?.channels.find((c) => c.address === `channel/${screen.channel}`);
  const own = side.data ? sidebarChannels(side.data).find((c) => c.name === screen.channel) : undefined;
  const parent = side.data ? sidebarChannels(side.data).find((c) => c.threads.some((t) => t.name === screen.channel)) : undefined;
  const threads = own?.threads ?? [];
  return (
    <div className="oaui-panel-body">
      <h3 className="oaui-cat">{ot('panel.channel')}</h3>
      <p className="oaui-panel-title"><ChannelName ch={{ title: ch?.title || own?.title || null, name: screen.channel }} /></p>
      {parent && screen.projectId && (
        <p className="oaui-muted"><Link href={paths.channel(screen.ws, parent.name, screen.projectId)}># <ChannelName ch={parent} /></Link></p>
      )}
      <h3 className="oaui-cat">{ot('panel.agents')}</h3>
      <Agents channel={screen.channel} participants={ch?.participants ?? []} />
      {screen.projectId && !parent && (
        <>
          <h3 className="oaui-cat">{ot('panel.threads')}</h3>
          {threads.length === 0 ? <p className="oaui-muted">{ot('panel.noThreads')}</p> : (
            <ul>
              {threads.map((t) => (
                <li key={t.id}>
                  <Link href={paths.channel(screen.ws, t.name, screen.projectId)} className="oaui-item">
                    <MessageSquareText size={12} /><span className="oaui-ellipsis"><ChannelName ch={t} /></span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}
