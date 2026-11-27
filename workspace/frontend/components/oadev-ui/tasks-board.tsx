'use client';

/**
 * Tasks: Kanban (parent → children) and the basic WBS (spec §3, §4).
 * State lives in the URL: ?view=wbs, ?parent=<tid>, ?sel=<tid>.
 * Cards never change state by dragging; the right panel runs the task's actions.
 */
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useMemo, useState } from 'react';
import { Plus } from 'lucide-react';
import type { Plan, TaskRow } from '@/lib/oadev-ui/client';
import { ot, type OtKey } from '@/lib/oadev-ui/i18n';
import { paths } from '@/lib/oadev-ui/routes';
import { age, COLUMNS, label, placeCards } from '@/lib/oadev-ui/tasks';
import { useShell } from './shell-context';
import { usePlan, useTasks } from './queries';

/** Children of a parent, as task rows (the plan's items carry their task's status). */
function childRows(plan: Plan | null | undefined, pid: string): { rows: TaskRow[]; itemStatus: Map<string, string> } {
  const rows: TaskRow[] = [];
  const itemStatus = new Map<string, string>();
  for (const i of plan?.items ?? []) {
    if (!i.task) continue;
    itemStatus.set(i.task.id, i.status);
    rows.push({
      id: i.task.id, project_id: pid, title: i.task.title || i.title, status: i.task.status, note: null, channel: null,
      assignee: i.assignee ? { member_id: null, kind: null, ref: i.assignee } : null,
      requested_at: null, started_at: null, completed_at: null, last_transition_at: null, stalled: false, requested_by: null,
    });
  }
  return { rows, itemStatus };
}

function Card({ t, href, selected, itemStatus }: { t: TaskRow; href: string; selected: boolean; itemStatus?: string }) {
  const sub = t.sub_tasks;
  return (
    <Link href={href} className={`oaui-card${selected ? ' sel' : ''}`} data-card={t.id} scroll={false}>
      <span className="oaui-card-title">{t.title}</span>
      <span className="oaui-card-meta">
        <span className="oaui-ellipsis">{t.assignee?.ref ?? ''}</span>
        <span className="oaui-mono">{age(t.last_transition_at ?? t.requested_at)}</span>
      </span>
      <span className="oaui-chips">
        {t.stalled && <span className="oaui-chip warn">{ot('board.stalled')}</span>}
        {itemStatus === 'submitted' && <span className="oaui-chip">{label('status', 'submitted')}</span>}
        {sub && <span className="oaui-chip" data-children>{ot('board.children', { done: sub.settled, all: sub.items })}</span>}
      </span>
    </Link>
  );
}

export function TasksBoard({ pid }: { pid: string }) {
  const { ws } = useShell();
  const router = useRouter();
  const params = useSearchParams();
  const view = params.get('view') === 'wbs' ? 'wbs' : 'kanban';
  const parent = params.get('parent') || undefined;
  const sel = params.get('sel') || undefined;
  const [onlyStalled, setOnlyStalled] = useState(false);
  const [who, setWho] = useState('');
  const top = useTasks(pid);
  const plan = usePlan(pid, parent);
  const parentRow = parent ? plan.data?.parent : undefined;

  const { rows, itemStatus } = useMemo(() => {
    if (parent) return childRows(plan.data?.current, pid);
    return { rows: top.data ?? [], itemStatus: undefined };
  }, [parent, plan.data, top.data, pid]);
  const assignees = [...new Set(rows.map((r) => r.assignee?.ref).filter(Boolean) as string[])].sort();
  const shown = rows.filter((r) => (!onlyStalled || r.stalled) && (!who || r.assignee?.ref === who));
  const cards = placeCards(shown, itemStatus);
  const declined = cards.filter((c) => c.column === 'declined').length;
  const loading = parent ? plan.isLoading : top.isLoading;

  const go = (q: { view?: 'kanban' | 'wbs'; parent?: string; sel?: string }) =>
    router.replace(paths.tasks(ws, pid, { view, parent, sel, ...q }), { scroll: false });
  const cardHref = (t: TaskRow) => {
    // a card with children goes down a level; others are selected (right panel)
    if (!parent && t.sub_tasks) return paths.tasks(ws, pid, { view, parent: t.id });
    return paths.tasks(ws, pid, { view, parent, sel: t.id });
  };

  return (
    <div className="oaui-screen">
      <div className="oaui-center-head">
        <span>{ot('screen.tasks')}</span>
        <div className="oaui-subtabs" role="tablist">
          {(['kanban', 'wbs'] as const).map((v) => (
            <button key={v} role="tab" aria-selected={view === v} className={view === v ? 'on' : ''} onClick={() => go({ view: v })}>
              {ot(`board.${v}` as OtKey)}
            </button>
          ))}
        </div>
        <Link className="oaui-btn oaui-head-btn" href={`?${new URLSearchParams({ ...Object.fromEntries(params), new: 'task' })}`} scroll={false}>
          <Plus size={14} />{ot('task.new')}
        </Link>
      </div>
      <div className="oaui-toolbar">
        {parent && (
          <span className="oaui-crumbs">
            <Link href={paths.tasks(ws, pid, { view })}>{ot('screen.tasks')}</Link> ＞ <span>{parentRow?.title ?? ''}</span>
            {' '}<Link href={paths.task(ws, pid, parent)} className="oaui-muted">（{ot('board.parentCrumb')}）</Link>
          </span>
        )}
        <select className="oaui-select" value={who} onChange={(e) => setWho(e.target.value)} aria-label={ot('task.assignee')}>
          <option value="">{ot('board.allAssignees')}</option>
          {assignees.map((a) => <option key={a} value={a}>{a}</option>)}
        </select>
        <label className="oaui-check"><input type="checkbox" checked={onlyStalled} onChange={(e) => setOnlyStalled(e.target.checked)} />{ot('board.onlyStalled')}</label>
      </div>
      {loading ? <div className="oaui-skeleton" /> : rows.length === 0 ? <div className="oaui-empty">{ot('board.empty')}</div> : view === 'kanban' ? (
        <div className="oaui-board">
          {COLUMNS.map((col) => {
            const list = cards.filter((c) => c.column === col);
            return (
              <section key={col} className="oaui-col" data-column={col}>
                <h3 className="oaui-col-head">
                  <span>{label('board.col', col)}</span>
                  <span className="oaui-mono oaui-muted">{ot('board.wip', { count: list.length })}</span>
                </h3>
                {list.map((c) => <Card key={c.task.id} t={c.task} href={cardHref(c.task)} selected={sel === c.task.id} itemStatus={c.itemStatus} />)}
              </section>
            );
          })}
          {declined > 0 && <p className="oaui-muted oaui-declined">{ot('board.declined', { count: declined })}</p>}
        </div>
      ) : (
        <Wbs pid={pid} rows={shown} parent={parent} sel={sel} itemStatus={itemStatus} />
      )}
    </div>
  );
}

function WbsRowView({ pid, t, code, depth, sel, itemStatus }: { pid: string; t: TaskRow; code: string; depth: number; sel?: string; itemStatus?: string }) {
  const { ws } = useShell();
  const [open, setOpen] = useState(false);
  const summary = !!t.sub_tasks;
  const status = itemStatus === 'accepted' ? 'accepted' : t.status;
  return (
    <>
      <tr className={sel === t.id ? 'sel' : ''} data-wbs={code} data-summary={summary || undefined}>
        <td className="oaui-mono">{code}</td>
        <td style={{ paddingLeft: 8 + depth * 16 }}>
          {summary && (
            <button className="oaui-link oaui-toggle" aria-expanded={open} onClick={() => setOpen((o) => !o)}>{open ? '▾' : '▸'}</button>
          )}
          <Link href={paths.tasks(ws, pid, { view: 'wbs', sel: t.id })} scroll={false}>{t.title}</Link>
        </td>
        {/* summary rows roll up their children only; assignee and state belong to leaves */}
        <td>{summary ? '' : t.assignee?.ref ?? ''}</td>
        <td>{summary ? '' : label('status', status)}</td>
        <td className="oaui-mono">{summary ? '' : age(t.last_transition_at ?? t.requested_at)}</td>
        <td className="oaui-mono">{t.sub_tasks ? `${t.sub_tasks.settled}/${t.sub_tasks.items}` : ''}</td>
      </tr>
      {summary && open && <WbsChildren pid={pid} tid={t.id} code={code} depth={depth + 1} sel={sel} />}
    </>
  );
}

function WbsChildren({ pid, tid, code, depth, sel }: { pid: string; tid: string; code: string; depth: number; sel?: string }) {
  const plan = usePlan(pid, tid);
  const { rows, itemStatus } = childRows(plan.data?.current, pid);
  if (plan.isLoading) return <tr><td colSpan={6}><div className="oaui-skeleton small" /></td></tr>;
  return <>{rows.map((r, i) => <WbsRowView key={r.id} pid={pid} t={r} code={`${code}.${i + 1}`} depth={depth} sel={sel} itemStatus={itemStatus.get(r.id)} />)}</>;
}

function Wbs({ pid, rows, sel, itemStatus }: { pid: string; rows: TaskRow[]; parent?: string; sel?: string; itemStatus?: Map<string, string> }) {
  return (
    <table className="oaui-table oaui-wbs">
      <thead>
        <tr><th>{ot('wbs.code')}</th><th>{ot('wbs.title')}</th><th>{ot('wbs.assignee')}</th><th>{ot('wbs.status')}</th><th>{ot('wbs.age')}</th><th>{ot('wbs.progress')}</th></tr>
      </thead>
      <tbody>
        {rows.map((t, i) => <WbsRowView key={t.id} pid={pid} t={t} code={String(i + 1)} depth={0} sel={sel} itemStatus={itemStatus?.get(t.id)} />)}
      </tbody>
    </table>
  );
}
