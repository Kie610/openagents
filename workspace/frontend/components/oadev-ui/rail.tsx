'use client';

import Link from 'next/link';
import { Home, MessagesSquare, Plus } from 'lucide-react';
import { ot } from '@/lib/oadev-ui/i18n';
import { paths, type Screen } from '@/lib/oadev-ui/routes';
import { useInbox, useProjects, useSidebar } from './queries';

const HOME_KINDS = new Set(['home', 'inbox', 'cross', 'knowledge', 'knowledgeEntry']);

function Badge({ n, name }: { n?: number; name: string }) {
  return n ? <span className="oaui-badge" data-badge={name}>{n > 99 ? '99+' : n}</span> : null;
}

function initials(name: string): string {
  const t = name.trim();
  if (!t) return '?';
  const words = t.split(/\s+/);
  return (words.length > 1 ? words[0][0] + words[1][0] : t.slice(0, 2)).toUpperCase();
}

export function Rail({ screen }: { screen: Screen }) {
  const { ws } = screen;
  const projects = useProjects();
  // U9 A-1: the project on screen follows its own fresh state at once (closing it drops it; the list re-read confirms it)
  const here = useSidebar(screen.projectId).data?.project;
  const shown = (projects.data ?? []).filter((p) => (here && here.id === p.id ? here.status : p.status) === 'active');
  const counts = useInbox().data?.counts;
  const at = (on: boolean) => `oaui-ric${on ? ' active' : ''}`;
  const inOther = screen.kind === 'other' || (screen.kind === 'conversation' && !screen.projectId);
  return (
    <nav className="oaui-rail" aria-label={ot('rail.projects')}>
      {/* home v2: home is the way in to the inbox too; its badge is the inbox count (one source) */}
      <Link href={paths.home(ws)} className={at(HOME_KINDS.has(screen.kind))} title={ot('rail.home')} aria-label={ot('rail.home')} data-rail-home>
        <Home size={20} />
        <Badge n={counts?.total} name="inbox" />
      </Link>
      <div className="oaui-sep" />
      <div className="oaui-rail-projects">
        {shown.map((p) => (
          <Link key={p.id} href={paths.project(ws, p.id)} className={at(screen.projectId === p.id)} title={p.name} aria-label={p.name}>
            {initials(p.name)}
            <Badge n={counts?.by_project[p.id]} name={`project-${p.id}`} />
          </Link>
        ))}
      </div>
      <div className="oaui-spacer" />
      <Link href={paths.other(ws)} className={at(inOther)} title={ot('rail.other')} aria-label={ot('rail.other')}>
        <MessagesSquare size={20} />
      </Link>
      {/* new project: always last, same place on every screen (cross-screen rule) */}
      <Link href="?new=project" className="oaui-ric oaui-ric-new" title={ot('rail.new')} aria-label={ot('rail.new')} scroll={false}>
        <Plus size={20} />
      </Link>
    </nav>
  );
}
