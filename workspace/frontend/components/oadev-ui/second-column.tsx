'use client';

/**
 * Second column. Inside a project it is the same on every screen (plan §1-1):
 * fixed items, then categories with their channels and threads, then the
 * uncategorized channels. Outside a project: the project list (home, inbox)
 * or the conversations that belong to no project ("その他").
 */
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import type { ReactNode } from 'react';
import { BookOpen, Bot, ChartNoAxesColumn, Hash, Inbox, MessageSquareText, Palette } from 'lucide-react';
import { ot, type OtKey } from '@/lib/oadev-ui/i18n';
import { paths, type Screen, type Section } from '@/lib/oadev-ui/routes';
import type { SidebarChannel } from '@/lib/oadev-ui/client';
import { useAllSidebars, useDiscover, useInbox, useProjectDetail, useSidebar } from './queries';
import { ChannelName, Skel } from './skel';
import { ProjectIcon } from './project-icon';

const FIXED: { key: OtKey; section: Section | null }[] = [
  { key: 'col2.fixed.overview', section: null },
  { key: 'col2.fixed.tasks', section: 'tasks' },
  { key: 'col2.fixed.issues', section: 'issues' },
  { key: 'col2.fixed.docs', section: 'docs' },
  { key: 'col2.fixed.team', section: 'team' },
  { key: 'col2.fixed.workflows', section: 'workflows' },
  { key: 'col2.fixed.retro', section: 'retro' },   // U9 A-1
];

function ChannelRow({ ws, pid, ch, current }: { ws: string; pid: string; ch: SidebarChannel; current?: string }) {
  return (
    <li>
      <Link href={paths.channel(ws, ch.name, pid)} className={`oaui-item${current === ch.name ? ' sel' : ''}`} data-jump>
        <Hash size={14} /><span className="oaui-ellipsis"><ChannelName ch={ch} /></span>
        {ch.brief && <span className="oaui-tag">{ot('col2.brief')}</span>}
        {ch.notify && <span className="oaui-tag">{ot('col2.notify')}</span>}
      </Link>
      {ch.threads.length > 0 && (
        <ul className="oaui-threads">
          {ch.threads.map((t) => (
            <li key={t.id}>
              <Link href={paths.channel(ws, t.name, pid)} className={`oaui-item thread${current === t.name ? ' sel' : ''}`} data-jump>
                <MessageSquareText size={12} /><span className="oaui-ellipsis"><ChannelName ch={t} /></span>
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
  const closed = s?.project.status === 'archived';   // U9 A-1: a closed project is read-only
  const canEdit = !!useProjectDetail(projectId).data?.can_edit && !closed;
  const params = useSearchParams();
  const open = (what: string) => { const p = new URLSearchParams(params); p.set('new', what); return `?${p}`; };
  return (
    <>
      <div className="oaui-col2-head oaui-col2-project">
        {s && <ProjectIcon name={s.project.name} icon={s.project.icon} size={24} />}
        <span className="oaui-ellipsis">{s ? s.project.name : <Skel w="8em" />}</span>
        {closed && <span className="oaui-tag" data-closed-tag>{ot('close.tag')}</span>}
        {canEdit && <Link className="oaui-icon oaui-look-open" href={open('project-look')} scroll={false} aria-label={ot('look.title')} title={ot('look.title')} data-open-look><Palette size={14} /></Link>}
      </div>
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
        {canEdit && (
          <div className="oaui-setup" data-setup>
            <Link href={open('channel')} scroll={false} className="oaui-link" data-new-channel>{ot('setup.addChannel')}</Link>
            <Link href={open('category')} scroll={false} className="oaui-link" data-new-category>{ot('setup.addCategory')}</Link>
            <Link href={open('arrange')} scroll={false} className="oaui-link" data-arrange>{ot('setup.arrangeShort')}</Link>
          </div>
        )}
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

/** Home v2 (Kie, 2026-11-27): the cross-project ways in only; projects are reached from the rail. */
function HomeColumn({ screen }: { screen: Screen }) {
  const total = useInbox().data?.counts.total;
  const items: { key: string; href: string; on: boolean; icon: ReactNode; label: string; count?: number }[] = [
    { key: 'cross', href: paths.home(screen.ws), on: screen.kind === 'home' || screen.kind === 'cross', icon: <ChartNoAxesColumn size={14} />, label: ot('screen.cross') },
    { key: 'inbox', href: paths.inbox(screen.ws), on: screen.kind === 'inbox', icon: <Inbox size={14} />, label: ot('screen.inbox'), count: total },
    { key: 'knowledge', href: paths.knowledge(screen.ws), on: screen.kind === 'knowledge' || screen.kind === 'knowledgeEntry', icon: <BookOpen size={14} />, label: ot('screen.knowledge') },
    // U13 J1: the agent directory is a cross-project way in (not on the rail)
    { key: 'agents', href: paths.agents(screen.ws), on: screen.kind === 'agents', icon: <Bot size={14} />, label: ot('screen.agents') },
  ];
  return (
    <>
      <div className="oaui-col2-head">{ot('screen.home')}</div>
      <div className="oaui-col2-scroll">
        <ul className="oaui-fixed">
          {items.map((i) => (
            <li key={i.key}>
              <Link href={i.href} className={`oaui-item${i.on ? ' sel' : ''}`} data-home-link={i.key}
                {...(i.key === 'cross' ? { 'data-cross-link': true } : i.key === 'knowledge' ? { 'data-knowledge-link': true } : {})}>
                {i.icon}<span className="oaui-ellipsis">{i.label}</span>
                {i.count ? <span className="oaui-count" data-col2-inbox>{i.count}</span> : null}
              </Link>
            </li>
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
                <Link href={paths.channel(screen.ws, c.name)} className={`oaui-item${screen.channel === c.name ? ' sel' : ''}`} data-jump>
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
