'use client';

import Link from 'next/link';
import { MessageSquareText } from 'lucide-react';
import { ot } from '@/lib/oadev-ui/i18n';
import { paths, type Screen } from '@/lib/oadev-ui/routes';
import { sidebarChannels } from '@/lib/oadev-ui/client';
import { useDiscover, useSidebar } from './queries';

/** Conversation screens: the channel, its agents, its threads. Other screens get theirs from U1 on. */
export function RightPanel({ screen }: { screen: Screen }) {
  const disc = useDiscover();
  const side = useSidebar(screen.projectId);
  if (screen.kind !== 'conversation' || !screen.channel) return null;
  const ch = disc.data?.channels.find((c) => c.address === `channel/${screen.channel}`);
  const own = side.data ? sidebarChannels(side.data).find((c) => c.name === screen.channel) : undefined;
  const parent = side.data ? sidebarChannels(side.data).find((c) => c.threads.some((t) => t.name === screen.channel)) : undefined;
  const threads = own?.threads ?? [];
  return (
    <div className="oaui-panel-body">
      <h3 className="oaui-cat">{ot('panel.channel')}</h3>
      <p className="oaui-panel-title">{ch?.title || own?.title || screen.channel}</p>
      {parent && screen.projectId && (
        <p className="oaui-muted"><Link href={paths.channel(screen.ws, parent.name, screen.projectId)}># {parent.title || parent.name}</Link></p>
      )}
      <h3 className="oaui-cat">{ot('panel.participants')}</h3>
      <ul>
        {(ch?.participants ?? []).map((p) => (
          <li key={p} className="oaui-item static"><span className="oaui-ellipsis">{p.replace(/^openagents:/, '')}</span></li>
        ))}
      </ul>
      {screen.projectId && !parent && (
        <>
          <h3 className="oaui-cat">{ot('panel.threads')}</h3>
          {threads.length === 0 ? <p className="oaui-muted">{ot('panel.noThreads')}</p> : (
            <ul>
              {threads.map((t) => (
                <li key={t.id}>
                  <Link href={paths.channel(screen.ws, t.name, screen.projectId)} className="oaui-item">
                    <MessageSquareText size={12} /><span className="oaui-ellipsis">{t.title || t.name}</span>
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
