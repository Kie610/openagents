'use client';

import Link from 'next/link';
import { Home, MessagesSquare, Plus } from 'lucide-react';
import { ot } from '@/lib/oadev-ui/i18n';
import { paths, type Screen } from '@/lib/oadev-ui/routes';
import { useProjects } from './queries';

function initials(name: string): string {
  const t = name.trim();
  if (!t) return '?';
  const words = t.split(/\s+/);
  return (words.length > 1 ? words[0][0] + words[1][0] : t.slice(0, 2)).toUpperCase();
}

export function Rail({ screen }: { screen: Screen }) {
  const { ws } = screen;
  const projects = useProjects();
  const at = (on: boolean) => `oaui-ric${on ? ' active' : ''}`;
  const inOther = screen.kind === 'other' || (screen.kind === 'conversation' && !screen.projectId);
  return (
    <nav className="oaui-rail" aria-label={ot('rail.projects')}>
      <Link href={paths.home(ws)} className={at(screen.kind === 'home')} title={ot('rail.home')} aria-label={ot('rail.home')}>
        <Home size={20} />
      </Link>
      <div className="oaui-sep" />
      <div className="oaui-rail-projects">
        {(projects.data ?? []).filter((p) => p.status === 'active').map((p) => (
          <Link key={p.id} href={paths.project(ws, p.id)} className={at(screen.projectId === p.id)} title={p.name} aria-label={p.name}>
            {initials(p.name)}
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
