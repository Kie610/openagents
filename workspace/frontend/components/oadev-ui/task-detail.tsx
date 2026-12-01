'use client';

/**
 * Task detail (spec §5) and the task panel used on the right of the detail and
 * of the board (§3). The read API (actions / blocked / next) is the only source
 * of what can be done.
 */
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useEffect, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Hash } from 'lucide-react';
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog';
import { patchTaskDates, type TaskDetail } from '@/lib/oadev-ui/client';
import { qk } from '@/lib/oadev-ui/keys';
import { ot, type OtKey } from '@/lib/oadev-ui/i18n';
import { paths } from '@/lib/oadev-ui/routes';
import { age, label, stages } from '@/lib/oadev-ui/tasks';
import { formatLocal } from '@/lib/oadev-ui/format';
import { auditName, principalName } from '@/lib/oadev-ui/u9';
import { useShell } from './shell-context';
import { useDeliverables, usePlan, useTask, useTaskAudit } from './queries';
import { errorText, TaskActions } from './task-actions';
import { Deliverables } from './deliverables';

function NextLine({ d }: { d: TaskDetail }) {
  if (!d.next) return <p className="oaui-muted">{ot('detail.noNext')}</p>;
  const actor = d.next.actor === 'sub_tasks' ? '子タスク' : d.next.actor === 'person' ? '人' : d.next.actor === 'requester' ? '依頼者'
    : d.next.actor === 'approver' ? '承認者' : d.next.actor === 'parent_assignee' ? '親タスクの担当' : d.next.actor === 'owner' ? 'owner' : d.next.actor || '—';
  if (d.next.ready) return <p className="oaui-next" data-next="ready">{ot('complete.ready')}</p>;   // U9 B-8
  return (
    <p className="oaui-next" data-next={d.next.action}>
      {ot('detail.nextLine', { actor, action: label('action', d.next.action), age: age(d.next.waiting_since) || '0m' })}
    </p>
  );
}

/** Planned start and due date (spec U5 §3). Editable by an owner or the assignee; others read them. */
function PlanDates({ pid, d }: { pid: string; d: TaskDetail }) {
  const { scope } = useShell();
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const t = d.task;
  // C (U9): the two dates are one form — a save sends both, and a re-read never wipes what is being typed
  const [vals, setVals] = useState({ planned_start: t.planned_start ?? '', due_date: t.due_date ?? '' });
  const [dirty, setDirty] = useState(false);
  // follow the server only when ITS dates change (a re-read), never when a save finishes: then the task still
  // carries the old dates until the re-read lands, and resetting here wiped the date just saved — a second date
  // typed in that window was then saved with the first one empty (found in the U12 regression)
  const editing = useRef({ dirty, busy });
  editing.current = { dirty, busy };
  useEffect(() => {
    if (!editing.current.dirty && !editing.current.busy) setVals({ planned_start: t.planned_start ?? '', due_date: t.due_date ?? '' });
  }, [t.planned_start, t.due_date]);
  const save = async () => {
    if (vals.planned_start === (t.planned_start ?? '') && vals.due_date === (t.due_date ?? '')) { setDirty(false); return; }
    setBusy(true);
    try {
      await patchTaskDates(pid, t.id, { planned_start: vals.planned_start || null, due_date: vals.due_date || null });
      setDirty(false);
      toast.success(ot('dates.saved'));
      void qc.invalidateQueries({ queryKey: qk.project(scope, pid) });
    } catch (e) {
      toast.error(ot('dialog.failed', { why: errorText(e) }));
    } finally {
      setBusy(false);
    }
  };
  if (!d.can_edit && !t.planned_start && !t.due_date) return null;
  return (
    <div className="oaui-dates" data-dates>
      {(['planned_start', 'due_date'] as const).map((f) => (
        <label key={f}>
          <span>{ot(`dates.${f}` as OtKey)}</span>
          {d.can_edit ? (
            <input type="date" lang="ja" className="oaui-input" data-date={f} disabled={busy} value={vals[f]}
              onChange={(e) => { setDirty(true); const v = e.target.value; setVals((cur) => ({ ...cur, [f]: v })); }}
              onBlur={() => { void save(); }} />
          ) : <span className="oaui-mono">{t[f] ?? '—'}</span>}
        </label>
      ))}
    </div>
  );
}

/** The current plan's items, short (the inbox preview and the task panel's review). */
export function PlanSummary({ pid, tid }: { pid: string; tid: string }) {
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

/**
 * Kie 2026-12-01: when it is someone's turn to check this task (a workflow gate, a plan, the final check, a
 * verification, accepting a request), say what is to be checked and show the things to look at, right above the
 * buttons — the card opens here, and the main button alone did not say what was being approved.
 */
function TurnReview({ pid, tid, d }: { pid: string; tid: string; d: TaskDetail }) {
  const { ws } = useShell();
  const r = d.review;
  const withWork = !!r && (r.kind === 'gate' || r.kind === 'verify' || r.kind === 'final');
  const dels = useDeliverables(pid, tid, withWork);
  if (!r) return null;
  return (
    <section className="oaui-review" data-review={r.kind}>
      <h3 className="oaui-cat">{ot('review.title')}</h3>
      {r.what && <p className="oaui-review-what" data-review-what>{r.what}</p>}
      {withWork && r.work_by && <p className="oaui-muted" data-review-by>{ot('review.workBy', { who: r.work_by })}</p>}
      {r.kind === 'plan' && r.plan?.proposed_by && <p className="oaui-muted" data-review-by>{ot('review.proposedBy', { who: principalName(r.plan.proposed_by) })}</p>}
      {withWork && (
        r.report ? (
          <figure className="oaui-review-report" data-review-report={r.report.report ? 'report' : 'post'}>
            <figcaption className="oaui-small oaui-muted">{ot(r.report.report ? 'review.report' : 'review.lastPost')}</figcaption>
            <blockquote>{r.report.text}</blockquote>
          </figure>
        ) : <p className="oaui-muted oaui-small" data-review-report="none">{ot('review.noReport')}</p>
      )}
      {withWork && (
        <div data-review-deliverables>
          <p className="oaui-small oaui-muted">{ot('review.deliverables')}</p>
          {dels.isLoading ? null : (dels.data ?? []).length === 0 ? <p className="oaui-muted oaui-small">{ot('review.noDeliverables')}</p> : (
            <ul className="oaui-plan-mini">
              {(dels.data ?? []).map((x) => (
                <li key={x.id}><Link href={paths.doc(ws, pid, x.to_doc_id)} data-review-deliverable={x.to_doc_id}>{x.to?.title ?? x.to_doc_id}</Link></li>
              ))}
            </ul>
          )}
        </div>
      )}
      {(r.kind === 'plan' || r.kind === 'final') && <PlanSummary pid={pid} tid={tid} />}
      <p className="oaui-review-links">
        {r.run && <Link className="oaui-link" href={paths.workflows(ws, pid, { sel: r.run.id })} data-review-run>{ot('review.openRun')}</Link>}
        {d.task.channel && <Link className="oaui-link" href={paths.channel(ws, d.task.channel, pid)} data-review-channel>{ot('review.openChannel')}</Link>}
        {(r.kind === 'plan' || r.kind === 'final') && <Link className="oaui-link" href={paths.task(ws, pid, tid, 'plan')} data-review-plan>{ot('review.openPlan')}</Link>}
      </p>
    </section>
  );
}

/** Right panel: whose turn, what this person can do, what they cannot and why. */
export function TaskPanel({ pid, tid }: { pid: string; tid: string }) {
  const { ws } = useShell();
  const q = useTask(pid, tid);
  const d = q.data;
  if (!d) return <div className="oaui-panel-body">{q.isError ? <p className="oaui-muted">{ot('screen.notFound')}</p> : <div className="oaui-skeleton" />}</div>;
  return (
    <div className="oaui-panel-body" data-task-panel={tid}>
      <p className="oaui-panel-title"><Link href={paths.task(ws, pid, tid)}>{d.task.title}</Link></p>
      <p className="oaui-muted">{label('status', d.task.status)}{d.task.assignee ? ` ・ ${d.task.assignee.display_name || d.task.assignee.ref}` : ''}</p>
      <Attempts pid={pid} d={d} />
      <h3 className="oaui-cat">{ot('detail.next')}</h3>
      <NextLine d={d} />
      <TurnReview pid={pid} tid={tid} d={d} />
      <h3 className="oaui-cat">{ot('detail.actions')}</h3>
      <TaskActions pid={pid} detail={d} />
      <PlanDates pid={pid} d={d} />
      {d.channel && d.task.channel && (
        <p className="oaui-own-channel">
          <Link className="oaui-nowrap" href={paths.channel(ws, d.task.channel, pid)}><Hash size={12} />{ot('detail.channel')}</Link>
          {d.channel.status === 'archived' && <span className="oaui-muted">{ot('detail.channelArchived')}</span>}
        </p>
      )}
    </div>
  );
}

/** N3 (§6.2): "returned → attempt 2" on the first attempt, "attempt 1 (why it was returned)" on the next one. */
function Attempts({ pid, d }: { pid: string; d: TaskDetail }) {
  const { ws } = useShell();
  const a = d.attempts;
  if (!a) return null;
  return (
    <div className="oaui-attempts" data-attempts>
      {a.previous?.task_id && (
        <p className="oaui-small" data-attempt-prev>
          <Link href={paths.task(ws, pid, a.previous.task_id)}>{ot('attempt.prev', { n: a.previous.attempt })}</Link>
          {a.previous.note && <span className="oaui-muted">{ot('attempt.why', { note: a.previous.note })}</span>}
        </p>
      )}
      {a.next && (
        <p className="oaui-small" data-attempt-next>
          <span className="oaui-chip warn">{ot('attempt.returned')}</span>
          <Link href={paths.task(ws, pid, a.next.task_id)}>{ot('attempt.next', { n: a.next.attempt })}</Link>
        </p>
      )}
    </div>
  );
}

function StageStrip({ d }: { d: TaskDetail }) {
  return (
    <>
      <ol className="oaui-stages" aria-label="段階">
        {stages(d).map((s) => (
          <li key={s.key} className={s.state} data-stage={s.key} aria-current={s.state === 'current' ? 'step' : undefined}>
            {ot(`stage.${s.key}` as OtKey)}
          </li>
        ))}
      </ol>
      {d.gate && (
        <p className="oaui-gate-line" data-gate={d.gate.step_key}>{ot('stage.gate', { step: d.gate.step_key, age: age(d.task.completed_at) || '—' })}</p>
      )}
    </>
  );
}

const TABS = ['plan', 'deliverables', 'audit'] as const;

type Tab = (typeof TABS)[number];

export function TaskDetailScreen({ pid, tid }: { pid: string; tid: string }) {
  const { ws } = useShell();
  const router = useRouter();
  const params = useSearchParams();
  const tab = (TABS as readonly string[]).includes(params.get('tab') || '') ? (params.get('tab') as Tab) : 'plan';
  const q = useTask(pid, tid);
  if (q.isError) return <div className="oaui-screen"><div className="oaui-center-head">{ot('screen.notFound')}</div></div>;
  return (
    <div className="oaui-screen">
      <div className="oaui-center-head oaui-ellipsis" data-task-title>{q.data?.task.title ?? ''}</div>
      <TaskDetailBody pid={pid} tid={tid} tab={tab} onTab={(x) => router.replace(paths.task(ws, pid, tid, x))} />
    </div>
  );
}

/**
 * Kie 2026-12-01: the Kanban card's detail icon opens the task large, in a dialog over the board: the detail on the
 * left, and on the right whose turn it is, what to check (approval: what is approved and its content) and the
 * buttons. The card itself still opens the right panel. Tabs switch inside the dialog (the board stays).
 */
export function TaskDetailModal({ pid, tid, onClose }: { pid: string; tid: string; onClose: () => void }) {
  const q = useTask(pid, tid);
  const [tab, setTab] = useState<Tab>('plan');
  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className="oaui oaui-dialog oaui-dialog-task" data-dialog="task-detail" data-task-modal={tid}>
        <DialogTitle data-task-title>{q.data?.task.title ?? ''}</DialogTitle>
        {q.isError ? <p className="oaui-muted">{ot('screen.notFound')}</p> : (
          <div className="oaui-task-modal">
            <div className="oaui-task-modal-main"><TaskDetailBody pid={pid} tid={tid} tab={tab} onTab={setTab} /></div>
            <aside className="oaui-task-modal-side"><TaskPanel pid={pid} tid={tid} /></aside>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

/** The task's detail (stages, note, plan / deliverables / history). The caller decides where a tab change goes. */
function TaskDetailBody({ pid, tid, tab, onTab }: { pid: string; tid: string; tab: Tab; onTab: (t: Tab) => void }) {
  const { ws } = useShell();
  const params = useSearchParams();
  const q = useTask(pid, tid);
  const plan = usePlan(pid, tab === 'plan' ? tid : undefined);
  const dels = useDeliverables(pid, tid, tab === 'deliverables');
  const audit = useTaskAudit(pid, tid, tab === 'audit');
  const d = q.data;
  // B-6: a plan can take more items (a superseding version that adopts every item) when its assignee / an owner may plan
  const canAddItems = !!d && !!plan.data?.current && plan.data.current.status === 'confirmed' && d.task.status === 'in_progress' && !!d.can_edit;
  const withNew = (extra: Record<string, string>) => `?${new URLSearchParams({ ...Object.fromEntries(params), ...extra })}`;
  const decomposeHref = withNew({ new: 'decompose' });
  const addHref = withNew({ new: 'decompose', add: '1' });
  return (
    <>
      {!d ? <div className="oaui-skeleton" /> : (
        <div className="oaui-detail">
          <div className="oaui-crumbs">
            <Link href={paths.tasks(ws, pid)}>{ot('screen.tasks')}</Link>
            {d.parent && <> ＞ <Link href={paths.task(ws, pid, d.parent.id)}>{d.parent.title}</Link></>}
          </div>
          <StageStrip d={d} />
          {d.task.note && <p className="oaui-note">{d.task.note}</p>}
          <div className="oaui-tabs" role="tablist">
            {TABS.map((t) => (
              <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? 'on' : ''}
                data-tab={t} onClick={() => onTab(t)}>
                {ot(`detail.tab.${t}` as OtKey)}
              </button>
            ))}
          </div>
          {tab === 'plan' && (
            plan.data?.current ? (
              <div className="oaui-plan">
                <p className="oaui-muted">{ot('detail.planStatus', { version: plan.data.current.version, status: label('plan', plan.data.current.status) })}</p>
                <table className="oaui-table">
                  <thead><tr><th>{ot('wbs.code')}</th><th>{ot('wbs.title')}</th><th>{ot('wbs.assignee')}</th><th>{ot('wbs.status')}</th><th>{ot('decomp.after')}</th><th>{ot('detail.verifications')}</th></tr></thead>
                  <tbody>
                    {plan.data.current.items.map((i) => (
                      <tr key={i.id} data-item={i.key}>
                        <td className="oaui-mono">{i.key}</td>
                        <td>{i.task ? <Link href={paths.task(ws, pid, i.task.id)}>{i.title}</Link> : i.title}</td>
                        <td>{i.assignee ?? ''}</td>
                        <td>{i.stage ? ot(`stage2.${i.stage}` as OtKey) : label('status', i.status)}</td>
                        <td className="oaui-mono" data-after={i.key}>{(i.after ?? []).map((k) => `← ${k}`).join(' ')}{(i.waiting_on ?? []).length > 0 && <span className="oaui-chip warn">{ot('decomp.waiting')}</span>}</td>
                        <td className="oaui-muted">{i.verifications.map((v) => `${label('verify', v.result)}（${principalName(v.verifier)}）`).join('、')}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {canAddItems && <Link className="oaui-link" href={addHref} scroll={false} data-add-items>{ot('decomp.addItems')}</Link>}
              </div>
            ) : plan.isLoading ? <p className="oaui-muted" /> : (
              <div className="oaui-empty" data-plan-empty>
                <p>{ot('detail.noPlan')}</p>
                {d.actions.some((a) => a.name === 'decompose') && (
                  <Link className="oaui-btn" href={decomposeHref} scroll={false} data-plan-decompose>{ot('decomp.start')}</Link>
                )}
              </div>
            )
          )}
          {tab === 'deliverables' && <Deliverables pid={pid} tid={tid} list={dels.data ?? []} loading={dels.isLoading} />}
          {tab === 'audit' && (
            audit.isError ? <p className="oaui-muted">{ot('detail.auditForbidden')}</p> : (
              <table className="oaui-table">
                <tbody>
                  {(audit.data ?? []).map((a) => (
                    <tr key={a.id}>
                      <td className="oaui-mono">{formatLocal(a.created_at)}</td>
                      <td data-audit-action={a.action}>{auditName(a.action)}</td>
                      <td>{principalName(a.actor.label ?? a.actor.ref)}</td>
                      <td className="oaui-muted">{a.reason ?? ''}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )
          )}
        </div>
      )}
    </>
  );
}
