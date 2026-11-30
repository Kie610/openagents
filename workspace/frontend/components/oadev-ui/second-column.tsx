'use client';

/**
 * Second column. Inside a project it is the same on every screen (plan §1-1):
 * fixed items, then categories with their channels and threads, then the
 * uncategorized channels. Outside a project: the project list (home, inbox)
 * or the conversations that belong to no project ("その他").
 */
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { useState, type DragEvent, type ReactNode } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { BookOpen, Bot, ChartNoAxesColumn, Hash, Inbox, MessageSquareText, Palette } from 'lucide-react';
import { ot, type OtKey } from '@/lib/oadev-ui/i18n';
import { paths, type Screen, type Section } from '@/lib/oadev-ui/routes';
import { orderCategories, withoutPinned, type SidebarChannel } from '@/lib/oadev-ui/client';
import { qk } from '@/lib/oadev-ui/keys';
import { applyLayout, layoutOf, moveInSidebar, orderBody, sameLayout, type SideDest, type SideDrag } from '@/lib/oadev-ui/u16';
import type { Sidebar } from '@/lib/oadev-ui/client';
import { useShell } from './shell-context';
import { useChannelIndex, useDiscover, useInbox, useProjectDetail, useSidebar } from './queries';
import { SignalBadge } from './signal-badge';
import type { SignalCell } from '@/lib/oadev-ui/n1';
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

/** U16-2: what a draggable row or heading needs from the column */
type Dnd = Record<string, unknown>;

/** N1 (case B): where a signal comes from is highlighted with the same badge as the rail */
function sigClass(cell?: SignalCell) {
  return cell && cell.red > 0 ? ' sig-red' : cell?.blue ? ' sig-blue' : '';
}

function ChannelRow({ ws, pid, ch, current, dnd }: { ws: string; pid: string; ch: SidebarChannel; current?: string; dnd?: Dnd }) {
  const sigs = useInbox().data?.counts.signals;
  const cell = sigs?.channels[ch.name];
  return (
    <li data-side-channel={ch.id} {...dnd}>
      <Link href={paths.channel(ws, ch.name, pid)} className={`oaui-item${current === ch.name ? ' sel' : ''}${sigClass(cell)}`} data-jump>
        <Hash size={14} /><span className="oaui-ellipsis"><ChannelName ch={ch} /></span>
        {ch.brief && <span className="oaui-tag">{ot('col2.brief')}</span>}
        {ch.notify && <span className="oaui-tag">{ot('col2.notify')}</span>}
        <SignalBadge cell={cell} name={`channel-${ch.name}`} inline />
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
  const sigs = useInbox().data?.counts.signals;   // N1: the one count
  const closed = s?.project.status === 'archived';   // U9 A-1: a closed project is read-only
  const canEdit = !!useProjectDetail(projectId).data?.can_edit && !closed;
  const params = useSearchParams();
  const open = (what: string) => { const p = new URLSearchParams(params); p.set('new', what); return `?${p}`; };
  // U16-2: drag categories and channels (the project's shared layout; owner / admin only, as the order API)
  const { scope } = useShell();
  const qc = useQueryClient();
  const [drag, setDrag] = useState<SideDrag | null>(null);
  const [mark, setMark] = useState<{ key: string; where: 'before' | 'after' | 'into' } | null>(null);
  const endDrag = () => { setDrag(null); setMark(null); };
  const commit = async (dest: SideDest) => {
    if (!s || !drag) return;
    const before = layoutOf(s);
    const next = moveInSidebar(before, drag, dest);
    endDrag();
    if (sameLayout(before, next)) return;
    const key = qk.sidebar(scope, projectId);
    // the column moves at once, and a re-read already on its way cannot put an older layout back (found in the
    // browser check: a slow re-read answered after a save, and the next drag saved that older layout)
    await qc.cancelQueries({ queryKey: key, exact: true });
    qc.setQueryData<Sidebar>(key, (old) => (old ? applyLayout(old, next) : old));
    try {
      const fresh = await orderCategories(projectId, orderBody(next));
      await qc.cancelQueries({ queryKey: key, exact: true });
      qc.setQueryData(key, fresh);
    } catch {
      toast.error(ot('side.saveFailed'));
      void qc.invalidateQueries({ queryKey: qk.sidebar(scope, projectId) });
    }
  };
  /** the props that make a row or a heading draggable and a drop place */
  const dnd = (self: SideDrag, place: (e: DragEvent) => { dest: SideDest; key: string; where: 'before' | 'after' | 'into' } | null): Dnd | undefined => {
    if (!canEdit) return undefined;
    const key = `${self.kind}:${self.id}`;
    return {
      draggable: true,
      'data-drop': mark?.key === key ? mark.where : undefined,
      'data-dragging': drag && drag.kind === self.kind && drag.id === self.id ? '' : undefined,
      onDragStart: (e: DragEvent) => { e.stopPropagation(); e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', self.id); setDrag(self); },
      onDragEnd: endDrag,
      onDragOver: (e: DragEvent) => {
        const p = place(e);
        if (!p) return;
        e.preventDefault(); e.stopPropagation(); e.dataTransfer.dropEffect = 'move';
        if (mark?.key !== p.key || mark.where !== p.where) setMark({ key: p.key, where: p.where });
      },
      onDrop: (e: DragEvent) => { const p = place(e); e.preventDefault(); e.stopPropagation(); if (p) void commit(p.dest); else endDrag(); },
    };
  };
  const half = (e: DragEvent) => { const r = (e.currentTarget as HTMLElement).getBoundingClientRect(); return (e.clientY - r.top) > r.height / 2; };
  const cats = s?.categories ?? [];
  const loose = s ? withoutPinned(s, s.uncategorized) : [];
  /** a channel row: before / after it, in its category (null = the uncategorized section, which keeps its order too) */
  const channelDnd = (ch: SidebarChannel, cat: string | null, list: SidebarChannel[]) => dnd({ kind: 'channel', id: ch.id }, (e) => {
    if (!drag || drag.kind !== 'channel') return null;
    const after = half(e);
    const next = list[list.findIndex((x) => x.id === ch.id) + 1]?.id ?? null;
    return { dest: { category: cat, before: after ? next : ch.id }, key: `channel:${ch.id}`, where: after ? 'after' : 'before' };
  });
  /** a category heading: a channel goes in at the end; a category goes before / after it */
  const categoryDnd = (cid: string) => dnd({ kind: 'category', id: cid }, (e) => {
    if (!drag) return null;
    if (drag.kind === 'channel') return { dest: { category: cid, before: null }, key: `category:${cid}`, where: 'into' };
    const after = half(e);
    const next = cats[cats.findIndex((c) => c.id === cid) + 1]?.id ?? null;
    return { dest: { category: null, before: after ? next : cid }, key: `category:${cid}`, where: after ? 'after' : 'before' };
  });
  const looseDrop = canEdit ? {
    onDragOver: (e: DragEvent) => { if (drag?.kind === 'channel') { e.preventDefault(); if (mark?.key !== 'loose') setMark({ key: 'loose', where: 'into' }); } },
    onDrop: (e: DragEvent) => { e.preventDefault(); if (drag?.kind === 'channel') void commit({ category: null, before: null }); else endDrag(); },
    'data-drop': mark?.key === 'loose' ? 'into' : undefined,
  } : {};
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
            const cell = f.section === 'tasks' ? sigs?.project_tasks?.[projectId] : undefined;   // N1: where the red comes from
            return (
              <li key={f.key}>
                <Link href={href} className={`oaui-item${on ? ' sel' : ''}${sigClass(cell)}`} data-col2-fixed={f.section ?? 'overview'}>
                  <span className="oaui-ellipsis">{ot(f.key)}</span>
                  {count !== undefined && <span className="oaui-count">{count}</span>}
                  <SignalBadge cell={cell} name={`tasks-${projectId}`} inline />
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
        {/* U18 (Kie): the brief channel and #通知 in a fixed section on top; not dragged, not arranged */}
        {s && (s.pinned ?? []).length > 0 && (
          <section data-side-pinned>
            <h3 className="oaui-cat">{ot('col2.pinned')}</h3>
            <ul>{(s.pinned ?? []).map((ch) => <ChannelRow key={ch.id} ws={ws} pid={projectId} ch={ch} current={screen.channel} />)}</ul>
          </section>
        )}
        {s?.categories.map((c) => {
          const shown = withoutPinned(s, c.channels);
          return (
            <section key={c.id} data-side-category={c.id}>
              <h3 className="oaui-cat" {...categoryDnd(c.id)}>{c.name}</h3>
              <ul>{shown.map((ch) => <ChannelRow key={ch.id} ws={ws} pid={projectId} ch={ch} current={screen.channel} dnd={channelDnd(ch, c.id, shown)} />)}</ul>
            </section>
          );
        })}
        {s && loose.length + (drag?.kind === 'channel' ? 1 : 0) > 0 && (
          <section data-side-loose {...looseDrop}>
            <h3 className="oaui-cat">{ot('col2.uncategorized')}</h3>
            <ul>{loose.map((ch) => <ChannelRow key={ch.id} ws={ws} pid={projectId} ch={ch} current={screen.channel} dnd={channelDnd(ch, null, loose)} />)}</ul>
          </section>
        )}
        {s && (s.system ?? []).length > 0 && (
          // N3 (N-a): the 作業連絡 channel, folded — agents' work instructions; people may read it, nobody is notified
          <details className="oaui-side-system" data-side-system open={(s.system ?? []).some((ch) => ch.name === screen.channel)}>
            <summary className="oaui-cat" title={ot('col2.systemHelp')}>{ot('col2.system')}</summary>
            <ul>{(s.system ?? []).map((ch) => <ChannelRow key={ch.id} ws={ws} pid={projectId} ch={ch} current={screen.channel} />)}</ul>
          </details>
        )}
      </div>
    </>
  );
}

/** Home v2 (Kie, 2026-11-27): the cross-project ways in only; projects are reached from the rail. */
function HomeColumn({ screen }: { screen: Screen }) {
  const home = useInbox().data?.counts.signals?.home;
  const items: { key: string; href: string; on: boolean; icon: ReactNode; label: string; count?: number }[] = [
    { key: 'cross', href: paths.home(screen.ws), on: screen.kind === 'home' || screen.kind === 'cross', icon: <ChartNoAxesColumn size={14} />, label: ot('screen.cross') },
    { key: 'inbox', href: paths.inbox(screen.ws), on: screen.kind === 'inbox', icon: <Inbox size={14} />, label: ot('screen.inbox') },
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
                {i.key === 'inbox' && <SignalBadge cell={home} name="col2-inbox" inline />}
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
  const { byChannel, loading } = useChannelIndex();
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
