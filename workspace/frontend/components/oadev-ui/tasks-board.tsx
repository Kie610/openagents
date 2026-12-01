'use client';

/**
 * Tasks: Kanban (parent → children) and WBS (spec U1 §3-4, U3-U4 §1-2).
 * State lives in the URL: ?view=wbs, ?parent=<tid>, ?sel=<tid>, ?open=<ids>.
 * Cards never change state by dragging; the right panel runs the task's actions.
 * WIP limits are the project's setting (owners edit them from the column head).
 * Counts are the rows themselves — no separate count API (U3-U4 §0).
 */
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useEffect, useMemo, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { PanelRightOpen, Plus } from 'lucide-react';
import { patchProject, runAction, type Plan, type TaskRow } from '@/lib/oadev-ui/client';
import { cardStep } from '@/lib/oadev-ui/u23';
import { ot, type OtKey } from '@/lib/oadev-ui/i18n';
import { qk } from '@/lib/oadev-ui/keys';
import { BOARD_VIEWS, paths, type BoardView } from '@/lib/oadev-ui/routes';
import { age, COLUMNS, label, placeCards, wipState } from '@/lib/oadev-ui/tasks';
import { rollup } from '@/lib/oadev-ui/u9';
import { useShell } from './shell-context';
import { useInbox, usePlan, useProjectDetail, useTasks } from './queries';
import { errorText } from './task-actions';
import { MetricsView, RangeSwitch } from './metrics';
import { ClosedBanner } from './retro';
import { WbsTimeline } from './wbs-timeline';
import { TaskDetailModal } from './task-detail';

interface ItemInfo { key: string; status: string; attempt: number; input?: boolean; after?: string[]; waiting?: boolean; stage?: string }

/** Children of a parent, as task rows (the plan's items carry their task's status). */
function childRows(plan: Plan | null | undefined, pid: string): { rows: TaskRow[]; items: Map<string, ItemInfo> } {
  const rows: TaskRow[] = [];
  const items = new Map<string, ItemInfo>();
  for (const i of plan?.items ?? []) {
    if (!i.task) continue;
    items.set(i.task.id, { key: i.key, status: i.status, attempt: i.attempt, input: !!i.input_doc, after: i.after ?? [], waiting: (i.waiting_on ?? []).length > 0, stage: i.stage });
    rows.push({
      id: i.task.id, project_id: pid, title: i.task.title || i.title, status: i.task.status, note: null, channel: null,
      assignee: i.assignee ? { member_id: null, kind: null, ref: i.assignee } : null,
      requested_at: null, started_at: null, completed_at: null, last_transition_at: null, stalled: false, requested_by: null,
    });
  }
  return { rows, items };
}

/** U23: the assignee's next step on the card — accept / start at once; the report opens the task's panel. */
function CardStep({ t, pid, href }: { t: TaskRow; pid: string; href: string }) {
  const { scope } = useShell();
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const step = cardStep(t.actions);
  if (!step) return null;
  if (step.kind === 'open') {
    return <Link href={href} scroll={false} className="oaui-link oaui-card-step" data-card-step="complete">{ot('card.openReport')}</Link>;
  }
  const go = async () => {
    setBusy(true);
    try {
      await runAction({ name: step.action, method: 'POST', path: `/projects/${pid}/tasks/${t.id}/${step.action}`, needs: [] });
      toast.success(ot('dialog.done'));
    } catch (e) {
      toast.error(ot('dialog.failed', { why: errorText(e) }));
    } finally {
      setBusy(false);
      void qc.invalidateQueries({ queryKey: qk.project(scope, pid) });
      void qc.invalidateQueries({ queryKey: [...qk.all(scope), 'inbox'] });
    }
  };
  return (
    <button type="button" className="oaui-btn oaui-card-step" disabled={busy} onClick={() => void go()} data-card-step={step.action}>
      {label('action', step.action)}
    </button>
  );
}

function Card({ t, href, detailHref, selected, item, pid }: { t: TaskRow; href: string; detailHref: string; selected: boolean; item?: ItemInfo; pid: string }) {
  const sub = t.sub_tasks;
  // Kie 2026-12-01: the 「タスク」 entry counted a workflow gate waiting on a done task, but no card said which one.
  // The card whose task is yours to act on is highlighted (red border + bold), even in 完了. No count on a card:
  // a task moves one step at a time, so there is one thing to check at most (Kie, the same day).
  const cell = useInbox().data?.counts.signals?.tasks?.[t.id];
  return (
    <div className="oaui-card-wrap">
    <Link href={detailHref} className="oaui-card-open" scroll={false} data-card-open={t.id} aria-label={ot('card.open')} title={ot('card.open')}>
      <PanelRightOpen size={14} />
    </Link>
    <Link href={href} className={`oaui-card${selected ? ' sel' : ''}${cell && cell.red > 0 ? ' sig-red' : cell?.blue ? ' sig-blue' : ''}`} data-card={t.id} scroll={false}>
      <span className="oaui-card-title">
        {item && <span className="oaui-mono oaui-key">{item.key}</span>}{t.title}
      </span>
      <span className="oaui-card-meta">
        <span className="oaui-ellipsis">{t.assignee?.ref ?? ''}</span>
        <span className="oaui-mono">{age(t.last_transition_at ?? t.requested_at)}</span>
      </span>
      <span className="oaui-chips">
        {t.issue_ref && <span className="oaui-chip" data-issue-chip>{ot('board.issue', { number: t.issue_ref.number })} {t.issue_ref.repo.split('/')[1]}</span>}
        {(t.work_state === 'awaiting_approval' || t.work_state === 'awaiting_verification') && (
          <span className="oaui-chip" data-awaiting={t.work_state}>{ot(`card.${t.work_state}` as OtKey)}</span>
        )}
        {t.stalled && <span className="oaui-chip warn">{ot('board.stalled')}</span>}
        {t.returned && <span className="oaui-chip" data-returned-done>{ot('attempt.returned')}</span>}
        {item?.status === 'submitted' && !t.work_state && <span className="oaui-chip">{label('status', 'submitted')}</span>}
        {item && item.attempt > 1 && <span className="oaui-chip warn" data-returned>{ot('board.attempt', { n: item.attempt })}</span>}
        {sub && <span className="oaui-chip" data-children>{ot('board.children', { done: sub.settled, all: sub.items })}</span>}
      </span>
    </Link>
    <CardStep t={t} pid={pid} href={href} />
    </div>
  );
}

export function TasksBoard({ pid }: { pid: string }) {
  const { ws, scope } = useShell();
  const router = useRouter();
  const qc = useQueryClient();
  const params = useSearchParams();
  const view: BoardView = (BOARD_VIEWS as readonly string[]).includes(params.get('view') || '') ? (params.get('view') as BoardView) : 'kanban';
  const chart = view === 'metrics';
  // an old link to the Gantt view opens the WBS, which now carries the Gantt (W1), keeping the selected task
  useEffect(() => {
    if (params.get('view') !== 'gantt') return;
    const p = new URLSearchParams(params);
    p.set('view', 'wbs');
    p.delete('range');
    router.replace(`?${p}`, { scroll: false });
  }, [params, router]);
  const range = params.get('range') || undefined;
  const parent = params.get('parent') || undefined;
  const sel = params.get('sel') || undefined;
  const detailTask = params.get('detail') || undefined;   // the task open in the large dialog (the card's detail icon)
  const [onlyStalled, setOnlyStalled] = useState(false);
  const [who, setWho] = useState('');
  const top = useTasks(pid);
  const plan = usePlan(pid, parent);
  const detail = useProjectDetail(pid);
  const limits = detail.data?.wip_limits ?? {};
  const parentRow = parent ? plan.data?.parent : undefined;
  const current = plan.data?.current;

  const { rows, items } = useMemo(() => {
    if (parent) return childRows(plan.data?.current, pid);
    return { rows: top.data ?? [], items: undefined };
  }, [parent, plan.data, top.data, pid]);
  const assignees = [...new Set(rows.map((r) => r.assignee?.ref).filter(Boolean) as string[])].sort();
  const shown = rows.filter((r) => (!onlyStalled || r.stalled) && (!who || r.assignee?.ref === who));
  const itemStatus = items ? new Map([...items].map(([k, v]) => [k, v.status])) : undefined;
  const cards = placeCards(shown, itemStatus);
  const declined = cards.filter((c) => c.column === 'declined').length;
  const loading = parent ? plan.isLoading : top.isLoading;

  const go = (q: { view?: BoardView; parent?: string; sel?: string }) =>
    router.replace(paths.tasks(ws, pid, { view, parent, sel, range, ...q }), { scroll: false });
  const cardHref = (t: TaskRow) => {
    // a card with children goes down a level; others are selected (right panel)
    if (!parent && t.sub_tasks) return paths.tasks(ws, pid, { view, parent: t.id });
    return paths.tasks(ws, pid, { view, parent, sel: t.id });
  };
  const editLimit = async (col: string) => {
    if (!detail.data?.can_edit) return;
    const raw = window.prompt(ot('wip.edit'), limits[col] ? String(limits[col]) : '');
    if (raw === null) return;
    const n = parseInt(raw, 10);
    const next = { ...limits };
    if (raw.trim() === '' || !(n > 0)) delete next[col];
    else next[col] = n;
    try {
      await patchProject(pid, { wip_limits: next });
      void qc.invalidateQueries({ queryKey: qk.project(scope, pid) });
    } catch (e) {
      toast.error(ot('dialog.failed', { why: errorText(e) }));
    }
  };

  return (
    <div className="oaui-screen">
      <div className="oaui-center-head">
        <span>{ot('screen.tasks')}</span>
        <div className="oaui-subtabs" role="tablist">
          {BOARD_VIEWS.map((v) => (
            <button key={v} role="tab" aria-selected={view === v} className={view === v ? 'on' : ''} data-view={v}
              onClick={() => go({ view: v, parent: v === 'metrics' ? undefined : parent, sel: undefined })}>
              {ot(`board.${v}` as OtKey)}
            </button>
          ))}
        </div>
        {detail.data?.status !== 'archived' && (
        <Link className="oaui-btn oaui-head-btn" href={`?${new URLSearchParams({ ...Object.fromEntries(params), new: 'task' })}`} scroll={false} data-new-task>
          <Plus size={14} />{ot('task.new')}
        </Link>
        )}
      </div>
      {detail.data?.status === 'archived' && <ClosedBanner pid={pid} />}
      {chart ? (
        <div className="oaui-toolbar"><RangeSwitch pid={pid} view="metrics" /></div>
      ) : (
      <div className="oaui-toolbar">
        {parent && (
          <span className="oaui-crumbs" data-crumbs>
            <Link href={paths.tasks(ws, pid, { view })}>{ot('screen.tasks')}</Link>
            {parentRow?.sub_task_of && <> ＞ <Link href={paths.tasks(ws, pid, { view, parent: parentRow.sub_task_of })}>…</Link></>}
            {' ＞ '}<Link href={paths.task(ws, pid, parent)}>{parentRow?.title ?? ''}</Link>
          </span>
        )}
        {parent && current && (
          <span className="oaui-muted" data-plan-line>
            {ot('board.planLine', { version: current.version, status: label('plan', current.status), final: ot(`final.${current.final_check.level}` as OtKey) })}
          </span>
        )}
        <select className="oaui-select" value={who} onChange={(e) => setWho(e.target.value)} aria-label={ot('task.assignee')}>
          <option value="">{ot('board.allAssignees')}</option>
          {assignees.map((a) => <option key={a} value={a}>{a}</option>)}
        </select>
        <label className="oaui-check"><input type="checkbox" checked={onlyStalled} onChange={(e) => setOnlyStalled(e.target.checked)} />{ot('board.onlyStalled')}</label>
      </div>
      )}
      {view === 'metrics' ? <MetricsView pid={pid} /> : loading ? <div className="oaui-skeleton" /> : rows.length === 0 ? <div className="oaui-empty">{ot('board.empty')}</div> : view === 'kanban' ? (
        <div className="oaui-board">
          {COLUMNS.map((col) => {
            const list = cards.filter((c) => c.column === col);
            const wip = wipState(list.length, limits[col]);
            return (
              <section key={col} className="oaui-col" data-column={col}>
                <h3 className="oaui-col-head">
                  <span>{label('board.col', col)}</span>
                  <button className={`oaui-mono oaui-wip${wip.over ? ' over' : ''}`} data-wip={col} title={wip.over ? ot('wip.over') : ot('wip.edit')}
                    disabled={!detail.data?.can_edit || col === 'done' || col === 'submitted'} onClick={() => editLimit(col)}>
                    {wip.text}
                  </button>
                </h3>
                {list.map((c) => <Card key={c.task.id} t={c.task} href={cardHref(c.task)} detailHref={paths.tasks(ws, pid, { view, parent, sel, range, detail: c.task.id })} selected={sel === c.task.id} item={items?.get(c.task.id)} pid={pid} />)}
              </section>
            );
          })}
          {declined > 0 && <p className="oaui-muted oaui-declined">{ot('board.declined', { count: declined })}</p>}
        </div>
      ) : (
        <>
          {/* U10 W1: the timeline is the main screen; the breakdown table is an aid, folded */}
          <WbsTimeline pid={pid} />
          <details className="oaui-aux" data-aux open={params.get('aux') === '1' || undefined}>
            <summary>{ot('w1.aux')}</summary>
            <Wbs pid={pid} rows={shown} sel={sel} items={items} />
          </details>
        </>
      )}
      {detailTask && (
        <TaskDetailModal pid={pid} tid={detailTask}
          onClose={() => router.replace(paths.tasks(ws, pid, { view, parent, sel, range }), { scroll: false })} />
      )}
    </div>
  );
}

// ------------------------------------------------------------------ WBS

function useOpen(): [Set<string>, (ids: string[], on: boolean) => void] {
  const router = useRouter();
  const params = useSearchParams();
  const open = new Set((params.get('open') || '').split(',').filter(Boolean));
  const set = (ids: string[], on: boolean) => {
    const next = new Set(open);
    for (const id of ids) { if (on) next.add(id); else next.delete(id); }
    const p = new URLSearchParams(params);
    if (next.size) p.set('open', [...next].join(',')); else p.delete('open');
    router.replace(`?${p}`, { scroll: false });
  };
  return [open, set];
}

/** U9 B-7: the roll-up by stage — a segmented bar (done-but-unverified is never green) and its text. */
export function Rollup({ stages }: { stages?: Record<string, number> | null }) {
  const r = rollup(stages);
  if (!r.total) return null;
  return (
    <span className="oaui-rollup" data-rollup={r.text}>
      <span className="oaui-rollup-bar" aria-hidden="true">
        {r.segments.filter((x) => x.count).map((x) => <span key={x.stage} className={`seg seg-${x.stage}`} style={{ flexGrow: x.count }} />)}
      </span>
      <span className="oaui-rollup-text">{r.text}</span>
    </span>
  );
}

function WbsRowView({ pid, t, code, depth, sel, item, open, setOpen, codes }: {
  pid: string; t: TaskRow; code: string; depth: number; sel?: string; item?: ItemInfo;
  open: Set<string>; setOpen: (ids: string[], on: boolean) => void; codes?: Map<string, string>;
}) {
  const { ws } = useShell();
  const summary = !!t.sub_tasks;
  const isOpen = open.has(t.id);
  const status = item?.status === 'accepted' ? 'accepted' : t.status;
  return (
    <>
      <tr className={sel === t.id ? 'sel' : ''} data-wbs={code} data-summary={summary || undefined}>
        <td className="oaui-mono">{code}</td>
        <td style={{ paddingLeft: 8 + depth * 16 }}>
          {summary && (
            <button className="oaui-link oaui-toggle" aria-expanded={isOpen} data-toggle={t.id} onClick={() => setOpen([t.id], !isOpen)}>{isOpen ? '▾' : '▸'}</button>
          )}
          <Link href={paths.tasks(ws, pid, { view: 'wbs', sel: t.id, open: [...open].join(',') || undefined })} scroll={false}>{t.title}</Link>
          {t.issue_ref && <span className="oaui-chip">{ot('board.issue', { number: t.issue_ref.number })}</span>}
        </td>
        {/* summary rows roll up their children only; assignee and state belong to leaves */}
        <td>{summary ? '' : t.assignee?.display_name || t.assignee?.ref || ''}</td>
        <td title={summary ? '' : age(t.last_transition_at ?? t.requested_at)}>
          {summary ? '' : item?.stage ? ot(`stage2.${item.stage}` as OtKey) : label('status', status)}
          {item?.waiting && <span className="oaui-chip danger" data-blocked-chip>{ot('wbs.blocked')}</span>}
        </td>
        <td className="oaui-mono" data-progress>{t.sub_tasks ? (t.sub_tasks.stages ? <Rollup stages={t.sub_tasks.stages} /> : `${t.sub_tasks.settled}/${t.sub_tasks.items}`) : ''}</td>
        <td className="oaui-mono">{t.due_date ?? ''}</td>
        <td className="oaui-muted" data-depends>
          {(item?.after ?? []).map((k) => <span key={k} className="oaui-mono">← {codes?.get(k) ?? k} </span>)}
          {item?.input ? ot('wbs.input') : ''}
        </td>
      </tr>
      {summary && isOpen && <WbsChildren pid={pid} tid={t.id} code={code} depth={depth + 1} sel={sel} open={open} setOpen={setOpen} />}
    </>
  );
}

function WbsChildren({ pid, tid, code, depth, sel, open, setOpen }: {
  pid: string; tid: string; code: string; depth: number; sel?: string; open: Set<string>; setOpen: (ids: string[], on: boolean) => void;
}) {
  const plan = usePlan(pid, tid);
  const { rows, items } = childRows(plan.data?.current, pid);
  if (plan.isLoading) return <tr><td colSpan={7}><div className="oaui-skeleton small" /></td></tr>;
  const codes = new Map(rows.map((r, i) => [items.get(r.id)?.key ?? '', `${code}.${i + 1}`]));
  return <>{rows.map((r, i) => <WbsRowView key={r.id} pid={pid} t={r} code={`${code}.${i + 1}`} depth={depth} sel={sel}
    item={items.get(r.id)} open={open} setOpen={setOpen} codes={codes} />)}</>;
}

function Wbs({ pid, rows, sel, items }: { pid: string; rows: TaskRow[]; sel?: string; items?: Map<string, ItemInfo> }) {
  const [open, setOpen] = useOpen();
  const summaries = rows.filter((r) => r.sub_tasks).map((r) => r.id);
  return (
    <>
      <div className="oaui-toolbar">
        <button className="oaui-link" data-expand-all onClick={() => setOpen(summaries, true)}>{ot('wbs.expandAll')}</button>
        <button className="oaui-link" data-collapse-all onClick={() => setOpen([...open], false)}>{ot('wbs.collapseAll')}</button>
      </div>
      <table className="oaui-table oaui-wbs">
        <thead>
          <tr><th>{ot('wbs.code')}</th><th>{ot('wbs.title')}</th><th>{ot('wbs.assignee')}</th><th>{ot('wbs.status')}</th><th>{ot('wbs.progress')}</th><th>{ot('wbs.due')}</th><th>{ot('wbs.depends')}</th></tr>
        </thead>
        <tbody>
          {rows.map((t, i) => <WbsRowView key={t.id} pid={pid} t={t} code={String(i + 1)} depth={0} sel={sel} item={items?.get(t.id)} open={open} setOpen={setOpen} />)}
        </tbody>
      </table>
    </>
  );
}
