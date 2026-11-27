'use client';

/**
 * Task detail (spec §5) and the task panel used on the right of the detail and
 * of the board (§3). The read API (actions / blocked / next) is the only source
 * of what can be done.
 */
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Hash } from 'lucide-react';
import { patchTaskDates, type TaskDetail } from '@/lib/oadev-ui/client';
import { qk } from '@/lib/oadev-ui/keys';
import { ot, type OtKey } from '@/lib/oadev-ui/i18n';
import { paths } from '@/lib/oadev-ui/routes';
import { age, label, stages } from '@/lib/oadev-ui/tasks';
import { useShell } from './shell-context';
import { useDeliverables, usePlan, useTask, useTaskAudit } from './queries';
import { errorText, TaskActions } from './task-actions';

function NextLine({ d }: { d: TaskDetail }) {
  if (!d.next) return <p className="oaui-muted">{ot('detail.noNext')}</p>;
  const actor = d.next.actor === 'sub_tasks' ? '子タスク' : d.next.actor === 'person' ? '人' : d.next.actor === 'requester' ? '依頼者'
    : d.next.actor === 'approver' ? '承認者' : d.next.actor === 'parent_assignee' ? '親タスクの担当' : d.next.actor === 'owner' ? 'owner' : d.next.actor || '—';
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
  const save = async (field: 'planned_start' | 'due_date', value: string) => {
    setBusy(true);
    try {
      await patchTaskDates(pid, t.id, { [field]: value || null });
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
            <input type="date" className="oaui-input" data-date={f} disabled={busy} defaultValue={t[f] ?? ''} key={t[f] ?? ''}
              onBlur={(e) => { if (e.target.value !== (t[f] ?? '')) void save(f, e.target.value); }} />
          ) : <span className="oaui-mono">{t[f] ?? '—'}</span>}
        </label>
      ))}
    </div>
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
      <p className="oaui-muted">{label('status', d.task.status)}{d.task.assignee ? ` ・ ${d.task.assignee.ref}` : ''}</p>
      <h3 className="oaui-cat">{ot('detail.next')}</h3>
      <NextLine d={d} />
      <h3 className="oaui-cat">{ot('detail.actions')}</h3>
      <TaskActions pid={pid} detail={d} />
      <PlanDates pid={pid} d={d} />
      {d.channel && d.task.channel && (
        <p className="oaui-own-channel">
          <Link href={paths.channel(ws, d.task.channel, pid)}><Hash size={12} /> {ot('detail.channel')}</Link>
          {d.channel.status === 'archived' && <span className="oaui-muted">{ot('detail.channelArchived')}</span>}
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

export function TaskDetailScreen({ pid, tid }: { pid: string; tid: string }) {
  const { ws } = useShell();
  const router = useRouter();
  const params = useSearchParams();
  const tab = (TABS as readonly string[]).includes(params.get('tab') || '') ? (params.get('tab') as (typeof TABS)[number]) : 'plan';
  const q = useTask(pid, tid);
  const plan = usePlan(pid, tab === 'plan' ? tid : undefined);
  const dels = useDeliverables(pid, tid, tab === 'deliverables');
  const audit = useTaskAudit(pid, tid, tab === 'audit');
  const d = q.data;
  if (q.isError) return <div className="oaui-screen"><div className="oaui-center-head">{ot('screen.notFound')}</div></div>;
  return (
    <div className="oaui-screen">
      <div className="oaui-center-head oaui-ellipsis" data-task-title>{d?.task.title ?? ''}</div>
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
                onClick={() => router.replace(paths.task(ws, pid, tid, t))}>
                {ot(`detail.tab.${t}` as OtKey)}
              </button>
            ))}
          </div>
          {tab === 'plan' && (
            plan.data?.current ? (
              <div className="oaui-plan">
                <p className="oaui-muted">{ot('detail.planStatus', { version: plan.data.current.version, status: label('plan', plan.data.current.status) })}</p>
                <table className="oaui-table">
                  <tbody>
                    {plan.data.current.items.map((i) => (
                      <tr key={i.id} data-item={i.key}>
                        <td className="oaui-mono">{i.key}</td>
                        <td>{i.task ? <Link href={paths.task(ws, pid, i.task.id)}>{i.title}</Link> : i.title}</td>
                        <td>{i.assignee ?? ''}</td>
                        <td>{label('status', i.status)}</td>
                        <td className="oaui-muted">{i.verifications.map((v) => `${label('verify', v.result)}（${v.verifier.replace(/^openagents:|^human:/, '')}）`).join('、')}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : <p className="oaui-muted">{plan.isLoading ? '' : ot('detail.noPlan')}</p>
          )}
          {tab === 'deliverables' && (
            (dels.data ?? []).length === 0 ? <p className="oaui-muted">{dels.isLoading ? '' : ot('detail.noDeliverables')}</p> : (
              <ul>{(dels.data ?? []).map((r) => <li key={r.id}>{r.to?.title ?? r.to_doc_id}{r.note ? ` — ${r.note}` : ''}</li>)}</ul>
            )
          )}
          {tab === 'audit' && (
            audit.isError ? <p className="oaui-muted">{ot('detail.auditForbidden')}</p> : (
              <table className="oaui-table">
                <tbody>
                  {(audit.data ?? []).map((a) => (
                    <tr key={a.id}>
                      <td className="oaui-mono">{a.created_at?.slice(0, 16).replace('T', ' ')}</td>
                      <td>{a.action}</td>
                      <td>{a.actor.kind === 'human' ? '人' : a.actor.kind === 'agent' ? 'エージェント' : a.actor.kind}: {a.actor.label ?? a.actor.ref}</td>
                      <td className="oaui-muted">{a.reason ?? ''}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )
          )}
        </div>
      )}
    </div>
  );
}
