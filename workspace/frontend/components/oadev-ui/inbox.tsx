'use client';

/**
 * The inbox (spec U2 §1): only what this person can press, oldest wait first.
 * Selecting a row opens its preview on the right (B2), where it can be decided
 * on the spot. Keys: j/k or arrows move, Enter or a = the main action (with a
 * confirmation), r = return / reject (with a reason), o = open the place.
 * Counts come from the API's `counts` — the same numbers as the rail badges.
 */
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useEffect, useMemo, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { INBOX_KINDS, markAllNotificationsRead, markNotificationRead, markSignalsRead, type InboxItem, type TaskAction } from '@/lib/oadev-ui/client';
import { bySection, SECTIONS } from '@/lib/oadev-ui/n1';
import { ot, type OtKey } from '@/lib/oadev-ui/i18n';
import { qk } from '@/lib/oadev-ui/keys';
import { paths } from '@/lib/oadev-ui/routes';
import { age, keyActions, label } from '@/lib/oadev-ui/tasks';
import { groupStalls, principalName } from '@/lib/oadev-ui/u9';
import { Skel } from './skel';
import { useShell } from './shell-context';
import { useInbox, usePlan, useProjects } from './queries';
import { ActionDialog } from './task-actions';
import { TaskPanel } from './task-detail';

/** N1 (theme 10): an elapsed time is red only past a day — 2 or 3 minutes is not urgent */
const LATE_MS = 24 * 3600 * 1000;
function isLate(since: string | null): boolean {
  return !!since && Date.now() - new Date(since).getTime() > LATE_MS;
}

export function placeOf(ws: string, it: InboxItem): string | null {
  if (it.ref.task_id && it.ref.project_id) return paths.task(ws, it.ref.project_id, it.ref.task_id);
  if (it.ref.channel) return paths.channel(ws, it.ref.channel, it.ref.project_id ?? undefined);
  return null;
}

function useInboxParams() {
  const params = useSearchParams();
  return { kind: params.get('kind') || undefined, project: params.get('project') || undefined, section: params.get('section') || undefined, sel: params.get('sel') || undefined, params };
}

function hrefWith(params: URLSearchParams, patch: Record<string, string | null>): string {
  const p = new URLSearchParams(params);
  for (const [k, v] of Object.entries(patch)) { if (v === null) p.delete(k); else p.set(k, v); }
  const qs = p.toString();
  return qs ? `?${qs}` : '?';
}

export function InboxScreen() {
  const { ws, scope } = useShell();
  const router = useRouter();
  const qc = useQueryClient();
  const { kind, project, section, sel, params } = useInboxParams();
  const q = useInbox({ kind, project, section });
  const all = useMemo(() => q.data?.items ?? [], [q.data]);
  // U9 A-2: stall rows fold per project (remembered on this device); folded rows are skipped by j / k
  const [openStalls, setOpenStalls] = useState<Set<string>>(() => {
    try { return new Set(JSON.parse(localStorage.getItem('oaui.inbox.openStalls') || '[]') as string[]); } catch { return new Set(); }
  });
  const toggleStalls = (key: string) => setOpenStalls((cur) => {
    const next = new Set(cur);
    if (next.has(key)) next.delete(key); else next.add(key);
    try { localStorage.setItem('oaui.inbox.openStalls', JSON.stringify([...next])); } catch { /* private mode */ }
    return next;
  });
  // N1: three sections — action (red) → stopped (a plain stall, blue, folded per project) → notices (blue, read last)
  const secs = useMemo(() => bySection(all), [all]);
  const stopped = useMemo(() => groupStalls(secs.stopped), [secs]);
  const items = useMemo(() => [
    ...secs.action,
    ...stopped.flatMap((r) => r.type === 'item' ? [r.item] : openStalls.has(r.key) || kind === 'stall' ? r.items : []),
    ...secs.info,
  ], [secs, stopped, openStalls, kind]);
  const unreadInfo = secs.info.filter((i) => !i.read).length;
  const projects = useProjects().data;
  const projectName = project ? projects?.find((p) => p.id === project)?.name ?? all[0]?.summary.where ?? project : null;
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: [...qk.all(scope), 'inbox'] });
  };
  const readOne = async (it: InboxItem) => {
    if (it.ref.notification_id) { try { await markNotificationRead(it.ref.notification_id); } finally { refresh(); } }
  };
  const readAll = async () => { try { await markAllNotificationsRead(); } finally { refresh(); } };
  const counts = q.data?.counts;
  // the selection as of the last key, so fast key presses do not wait for the URL to re-render
  const selRef = useRef<string | undefined>(sel);
  useEffect(() => { selRef.current = sel; }, [sel]);
  const selected = items.find((i) => i.id === sel) ?? null;
  const [dialog, setDialog] = useState<{ action: TaskAction; preset?: 'accepted' | 'returned' } | null>(null);
  const row = (it: InboxItem) => (
    <li key={it.id} role="option" aria-selected={sel === it.id} className={`${sel === it.id ? 'sel' : ''}${it.read ? ' read' : ''}`} data-item={it.id}
      data-level={it.level} data-read={it.read ? '' : undefined} onClick={() => select(it.id)}>
      <span className={`oaui-tag kind-${it.kind}`}>{ot(`inbox.kind.${it.kind}` as OtKey)}</span>
      <span className="oaui-inbox-what oaui-ellipsis">{it.summary.what}</span>
      <span className="oaui-muted oaui-ellipsis">{[it.summary.where, it.summary.who ? principalName(it.summary.who) : null].filter(Boolean).join(' ・ ')}</span>
      {it.stalled && it.kind !== 'stall' && <span className="oaui-chip warn">{ot('board.stalled')}</span>}
      {it.reminded && <span className="oaui-chip warn" data-reminded>{ot('inbox.reminded')}</span>}
      {it.shared && <span className="oaui-chip" data-shared>{ot('inbox.shared')}</span>}
      {it.about && <span className={`oaui-chip about-${it.about.kind}`} data-about={it.about.kind}>{it.about.label}</span>}
      {it.read && <span className="oaui-muted oaui-small">{ot('inbox.read')}</span>}
      {it.section === 'info' && !it.read && it.ref.notification_id && (
        <button className="oaui-link oaui-small" data-mark-read={it.id} onClick={(e) => { e.stopPropagation(); void readOne(it); }}>{ot('inbox.markRead')}</button>
      )}
      <span className={`oaui-mono oaui-wait${isLate(it.waiting_since) ? ' late' : ''}`} data-late={isLate(it.waiting_since) ? '' : undefined}>{age(it.waiting_since)}</span>
    </li>
  );
  const select = (id: string | null) => { selRef.current = id ?? undefined; router.replace(hrefWith(params, { sel: id }), { scroll: false }); };

  // keyboard (outside inputs and dialogs)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (dialog || e.ctrlKey || e.metaKey || e.altKey) return;
      if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable)) return;
      if (document.querySelector('[role="dialog"]')) return;
      const cur = items.find((i) => i.id === selRef.current) ?? null;
      const at = cur ? items.indexOf(cur) : -1;
      if (e.key === 'j' || e.key === 'ArrowDown') { e.preventDefault(); const n = items[Math.min(items.length - 1, at + 1)]; if (n) select(n.id); return; }
      if (e.key === 'k' || e.key === 'ArrowUp') { e.preventDefault(); const n = items[Math.max(0, at - 1)]; if (n) select(n.id); return; }
      if (!cur) return;
      const { yes, no } = keyActions(cur.actions, cur.ref.approval_id);
      if ((e.key === 'Enter' || e.key === 'a') && yes) { e.preventDefault(); setDialog({ action: yes, preset: 'accepted' }); return; }
      if (e.key === 'r' && no) { e.preventDefault(); setDialog({ action: no, preset: 'returned' }); return; }
      if (e.key === 'o') { const to = placeOf(ws, cur); if (to) { e.preventDefault(); router.push(to); } }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [items, selected, dialog, ws]);

  const done = () => {
    setDialog(null);
    void qc.invalidateQueries({ queryKey: [...qk.all(scope), 'inbox'] });
    void qc.invalidateQueries({ queryKey: [...qk.all(scope), 'project'] });
  };

  return (
    <div className="oaui-screen" data-inbox>
      <div className="oaui-center-head">
        <span>{ot('screen.inbox')}</span>
        <span className="oaui-count-badge" data-inbox-total>{counts ? (section ? all.filter((i) => !i.read).length : counts.total) : <Skel w="1.5em" />}</span>
        {projectName && (
          <span className="oaui-chip" data-inbox-project={project}>{ot('inbox.projectChip', { name: projectName })}
            <Link className="oaui-link" href={hrefWith(params, { project: null, sel: null })} scroll={false} aria-label={ot('inbox.projectClear')}> ×</Link>
          </span>
        )}
        <span className="oaui-muted oaui-keys" title={ot('inbox.keysHelp')}>{ot('inbox.keys')}</span>
      </div>
      <div className="oaui-toolbar oaui-kinds" role="tablist">
        <Link role="tab" aria-selected={!kind} className={!kind ? 'on' : ''} href={hrefWith(params, { kind: null, sel: null })} scroll={false}>
          {ot('inbox.all')} <span className="oaui-mono" data-kind-count="all">{counts ? counts.total : <Skel w="1.2em" />}</span>
        </Link>
        {INBOX_KINDS.map((k) => (
          <Link key={k} role="tab" aria-selected={kind === k} className={kind === k ? 'on' : ''} href={hrefWith(params, { kind: k, sel: null })} scroll={false}>
            {ot(`inbox.kind.${k}` as OtKey)} <span className="oaui-mono" data-kind-count={k}>{counts ? counts.by_kind[k] ?? 0 : <Skel w="1.2em" />}</span>
          </Link>
        ))}
      </div>
      {q.isLoading ? <div className="oaui-skeleton" /> : all.length === 0 ? <div className="oaui-empty">{ot('inbox.empty')}</div> : (
        <div className="oaui-inbox-sections">
          {SECTIONS.map((sec) => secs[sec].length === 0 ? null : (
            <section key={sec} data-inbox-section={sec} className={`oaui-inbox-section sec-${sec}`}>
              <h3 className="oaui-cat">
                {ot(`inbox.section.${sec}` as OtKey)}
                {sec !== 'info' && <span className="oaui-muted oaui-small"> {ot(`inbox.section.${sec}Hint` as OtKey)}</span>}
                {sec === 'info' && unreadInfo > 0 && (
                  <button className="oaui-link oaui-small" data-mark-all-read onClick={() => void readAll()}>{ot('inbox.markAllRead')}</button>
                )}
              </h3>
              <ul className="oaui-inbox" role="listbox" aria-label={ot(`inbox.section.${sec}` as OtKey)}>
                {sec !== 'stopped' ? secs[sec].map(row) : stopped.map((r) => r.type === 'item' ? row(r.item) : kind === 'stall' ? r.items.map(row) : (
                  <li key={`stalls:${r.key}`} className="oaui-stall-group" data-stall-group={r.key}>
                    <button className="oaui-link" aria-expanded={openStalls.has(r.key)} onClick={() => toggleStalls(r.key)} data-stall-toggle={r.key}>
                      {openStalls.has(r.key) ? '▾' : '▸'} {ot('inbox.stallGroup', { name: r.project || ot('inbox.noProject'), n: r.items.length })}
                    </button>
                    {openStalls.has(r.key) && <ul>{r.items.map(row)}</ul>}
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
      )}
      {dialog && <ActionDialog action={dialog.action} preset={dialog.preset} onClose={() => setDialog(null)} onDone={done} />}
    </div>
  );
}

function PlanSummary({ pid, tid }: { pid: string; tid: string }) {
  const plan = usePlan(pid, tid);
  const cur = plan.data?.current;
  if (!cur) return null;
  return (
    <>
      <h3 className="oaui-cat">{ot('detail.tab.plan')}</h3>
      <ul className="oaui-plan-mini">
        {cur.items.map((i) => (
          <li key={i.id}><span className="oaui-mono">{i.key}</span> {i.title} <span className="oaui-muted">{label('status', i.status)}</span></li>
        ))}
      </ul>
    </>
  );
}

/** Right panel of the inbox: the selected row, decidable on the spot. */
export function InboxPreview() {
  const { ws, scope } = useShell();
  const router = useRouter();
  const qc = useQueryClient();
  const { kind, project, section, sel } = useInboxParams();
  const q = useInbox({ kind, project, section });
  const it = q.data?.items.find((i) => i.id === sel);
  const [dialog, setDialog] = useState<TaskAction | null>(null);
  if (!it) return null;
  const to = placeOf(ws, it);
  if (it.ref.task_id && it.ref.project_id) {
    return (
      <div data-preview={it.id}>
        <TaskPanel pid={it.ref.project_id} tid={it.ref.task_id} />
        <div className="oaui-panel-body"><PlanSummary pid={it.ref.project_id} tid={it.ref.task_id} /></div>
      </div>
    );
  }
  return (
    <div className="oaui-panel-body" data-preview={it.id}>
      <p className="oaui-panel-title">{it.summary.what}</p>
      <p className="oaui-muted">{[it.summary.where, it.summary.who].filter(Boolean).join(' ・ ')} ・ {ot('inbox.waiting', { age: age(it.waiting_since) || '0m' })}</p>
      {(it.kind === 'mention' || it.kind === 'notice' || it.kind === 'no_approver') && it.summary.excerpt && <blockquote className="oaui-excerpt">{it.summary.excerpt}</blockquote>}
      {it.details != null && <pre className="oaui-details oaui-mono">{typeof it.details === 'string' ? it.details : JSON.stringify(it.details, null, 2)}</pre>}
      <div className="oaui-actions">
        {it.section === 'info' && !it.read && it.ref.notification_id && (
          <button className="oaui-link" data-preview-mark-read onClick={async () => {
            try { await markNotificationRead(it.ref.notification_id!); } finally { void qc.invalidateQueries({ queryKey: [...qk.all(scope), 'inbox'] }); }
          }}>{ot('inbox.markRead')}</button>
        )}
        {it.actions.map((a) => (
          <button key={a.name} className={`oaui-btn${a.name === 'approve' ? '' : ' ghost'}`} data-action={a.name} onClick={() => setDialog(a)}>{label('action', a.name)}</button>
        ))}
        {to && (
          <button className="oaui-link" onClick={async () => {
            if (it.kind === 'mention' && it.ref.channel) { try { await markSignalsRead(it.ref.channel); } catch { /* still open it */ } }
            if (it.kind === 'notice' && it.ref.notification_id && !it.read) { try { await markNotificationRead(it.ref.notification_id); } catch { /* still open it */ } }
            void qc.invalidateQueries({ queryKey: [...qk.all(scope), 'inbox'] });
            router.push(to);
          }}>{ot('inbox.open')}</button>
        )}
      </div>
      {dialog && <ActionDialog action={dialog} onClose={() => setDialog(null)} onDone={() => {
        setDialog(null);
        void qc.invalidateQueries({ queryKey: [...qk.all(scope), 'inbox'] });
      }} />}
    </div>
  );
}
