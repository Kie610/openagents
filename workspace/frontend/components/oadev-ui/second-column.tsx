'use client';

/**
 * Second column. Inside a project it is the same on every screen (plan §1-1):
 * fixed items, then categories with their channels and threads, then the
 * uncategorized channels. Outside a project: the project list (home, inbox)
 * or the conversations that belong to no project ("その他").
 */
import Link from 'next/link';
import { BookOpen, ChartNoAxesColumn, Hash, MessageSquareText } from 'lucide-react';
import { ot, type OtKey } from '@/lib/oadev-ui/i18n';
import { paths, type Screen, type Section } from '@/lib/oadev-ui/routes';
import type { SidebarChannel } from '@/lib/oadev-ui/client';
import { useAllSidebars, useDiscover, useProjects, useSidebar } from './queries';

const FIXED: { key: OtKey; section: Section | null }[] = [
  { key: 'col2.fixed.overview', section: null },
  { key: 'col2.fixed.tasks', section: 'tasks' },
  { key: 'col2.fixed.issues', section: 'issues' },
  { key: 'col2.fixed.docs', section: 'docs' },
  { key: 'col2.fixed.team', section: 'team' },
  { key: 'col2.fixed.workflows', section: 'workflows' },
];

function ChannelRow({ ws, pid, ch, current }: { ws: string; pid: string; ch: SidebarChannel; current?: string }) {
  return (
    <li>
      <Link href={paths.channel(ws, ch.name, pid)} className={`oaui-item${current === ch.name ? ' sel' : ''}`}>
        <Hash size={14} /><span className="oaui-ellipsis">{ch.title || ch.name}</span>
        {ch.brief && <span className="oaui-tag">{ot('col2.brief')}</span>}
        {ch.notify && <span className="oaui-tag">{ot('col2.notify')}</span>}
      </Link>
      {ch.threads.length > 0 && (
        <ul className="oaui-threads">
          {ch.threads.map((t) => (
            <li key={t.id}>
              <Link href={paths.channel(ws, t.name, pid)} className={`oaui-item thread${current === t.name ? ' sel' : ''}`}>
                <MessageSquareText size={12} /><span className="oaui-ellipsis">{t.title || t.name}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

function ProjectColumn({ screen }: { screen: Screen }) {
  const { ws, projectId = '' } = screen;
  const side = useSidebar(projectId);
  const s = side.data;
  return (
    <>
      <div className="oaui-col2-head oaui-ellipsis">{s?.project.name ?? ''}</div>
      <div className="oaui-col2-scroll">
        <ul className="oaui-fixed">
          {FIXED.map((f) => {
            const href = f.section ? paths.section(ws, projectId, f.section) : paths.project(ws, projectId);
            // a document and a task belong to their section (the fixed items stay the same, plan §1-1)
            const kind = screen.kind === 'doc' ? 'docs' : screen.kind === 'task' ? 'tasks' : screen.kind;
            const on = f.section ? kind === f.section : kind === 'overview';
            const count = f.section === 'tasks' ? s?.fixed.tasks.open : f.section === 'docs' ? s?.fixed.docs : f.section === 'team' ? s?.fixed.members : undefined;
            return (
              <li key={f.key}>
                <Link href={href} className={`oaui-item${on ? ' sel' : ''}`}>
                  <span className="oaui-ellipsis">{ot(f.key)}</span>
                  {count !== undefined && <span className="oaui-count">{count}</span>}
                </Link>
              </li>
            );
          })}
        </ul>
        {side.isError && <p className="oaui-muted">{ot('col2.loadFailed')}</p>}
        {s?.categories.map((c) => (
          <section key={c.id}>
            <h3 className="oaui-cat">{c.name}</h3>
            <ul>{c.channels.map((ch) => <ChannelRow key={ch.id} ws={ws} pid={projectId} ch={ch} current={screen.channel} />)}</ul>
          </section>
        ))}
        {s && s.uncategorized.length > 0 && (
          <section>
            <h3 className="oaui-cat">{ot('col2.uncategorized')}</h3>
            <ul>{s.uncategorized.map((ch) => <ChannelRow key={ch.id} ws={ws} pid={projectId} ch={ch} current={screen.channel} />)}</ul>
          </section>
        )}
      </div>
    </>
  );
}

function HomeColumn({ screen }: { screen: Screen }) {
  const projects = useProjects();
  const list = (projects.data ?? []).filter((p) => p.status === 'active');
  return (
    <>
      <div className="oaui-col2-head">{ot('col2.projects')}</div>
      <div className="oaui-col2-scroll">
        <ul className="oaui-fixed">
          <li>
            <Link href={paths.cross(screen.ws)} className={`oaui-item${screen.kind === 'cross' ? ' sel' : ''}`} data-cross-link>
              <ChartNoAxesColumn size={14} /><span className="oaui-ellipsis">{ot('screen.cross')}</span>
            </Link>
          </li>
          <li>
            <Link href={paths.knowledge(screen.ws)} className={`oaui-item${screen.kind === 'knowledge' || screen.kind === 'knowledgeEntry' ? ' sel' : ''}`} data-knowledge-link>
              <BookOpen size={14} /><span className="oaui-ellipsis">{ot('screen.knowledge')}</span>
            </Link>
          </li>
        </ul>
        {projects.isError && <p className="oaui-muted">{ot('col2.loadFailed')}</p>}
        {projects.isSuccess && list.length === 0 && <p className="oaui-muted">{ot('col2.noProjects')}</p>}
        <ul>
          {list.map((p) => (
            <li key={p.id}><Link href={paths.project(screen.ws, p.id)} className="oaui-item"><span className="oaui-ellipsis">{p.name}</span></Link></li>
          ))}
        </ul>
      </div>
    </>
  );
}

function OtherColumn({ screen }: { screen: Screen }) {
  const disc = useDiscover();
  const { byChannel, loading } = useAllSidebars();
  const loose = (disc.data?.channels ?? [])
    .filter((c) => c.status !== 'deleted' && c.status !== 'archived')
    .map((c) => ({ ...c, name: c.address.replace(/^channel\//, '') }))
    .filter((c) => !byChannel.has(c.name))
    .sort((a, b) => (b.last_event_at ?? 0) - (a.last_event_at ?? 0));
  return (
    <>
      <div className="oaui-col2-head">{ot('col2.other')}</div>
      <div className="oaui-col2-scroll">
        {disc.isError && <p className="oaui-muted">{ot('col2.loadFailed')}</p>}
        {!loading && (
          <ul>
            {loose.map((c) => (
              <li key={c.name}>
                <Link href={paths.channel(screen.ws, c.name)} className={`oaui-item${screen.channel === c.name ? ' sel' : ''}`}>
                  <Hash size={14} /><span className="oaui-ellipsis">{c.title || c.name}</span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </div>
    </>
  );
}

export function SecondColumn({ screen }: { screen: Screen }) {
  let body;
  if (screen.projectId) body = <ProjectColumn screen={screen} />;
  else if (screen.kind === 'other' || screen.kind === 'conversation') body = <OtherColumn screen={screen} />;
  else body = <HomeColumn screen={screen} />;
  return <nav className="oaui-col2">{body}</nav>;
}
