'use client';

/**
 * Workflows (spec U6 §6): runs and definitions. Selecting a run opens the right
 * panel (B2) with the step strip — the run's snapshot in order, each with the
 * state of its latest attempt — the gate (decided with the same approval call
 * as everywhere else) and the owner actions. can_manage comes from the API.
 */
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Plus } from 'lucide-react';
import {
  archiveWorkflow, createWorkflow, decideApproval, getRun, listRuns, listWorkflows, runAct, startRun,
  type WfStepSpec,
} from '@/lib/oadev-ui/client';
import { formatStamp } from '@/lib/oadev-ui/format';
import { ot, type OtKey } from '@/lib/oadev-ui/i18n';
import { qk } from '@/lib/oadev-ui/keys';
import { paths } from '@/lib/oadev-ui/routes';
import { label } from '@/lib/oadev-ui/tasks';
import { useFallbackInterval, useShell } from './shell-context';
import { useApproval } from './queries';
import { errorText } from './task-actions';
import { PHASES, stepStates } from '@/lib/oadev-ui/u6';

const stamp = (s: string | null | undefined) => (s ? formatStamp(s) : '—');

function useWf(pid: string) {
  const { scope } = useShell();
  const poll = useFallbackInterval(15_000);
  const runs = useQuery({ queryKey: qk.runs(scope, pid), queryFn: () => listRuns(pid), refetchInterval: poll });
  const defs = useQuery({ queryKey: qk.workflows(scope, pid), queryFn: () => listWorkflows(pid) });
  return { runs, defs };
}

export function WorkflowsScreen({ pid }: { pid: string }) {
  const { ws, scope } = useShell();
  const router = useRouter();
  const qc = useQueryClient();
  const params = useSearchParams();
  const tab = params.get('tab') === 'definitions' ? 'definitions' : 'runs';
  const sel = params.get('sel') || undefined;
  const { runs, defs } = useWf(pid);
  const [creating, setCreating] = useState(false);
  const manage = !!(defs.data?.can_manage || runs.data?.can_manage);
  const start = async (wid: string) => {
    try {
      const r = await startRun(wid);
      void qc.invalidateQueries({ queryKey: qk.project(scope, pid) });
      router.replace(paths.workflows(ws, pid, { sel: r.run.id }), { scroll: false });
    } catch (e) { toast.error(ot('dialog.failed', { why: errorText(e) })); }
  };
  return (
    <div className="oaui-screen" data-workflows>
      <div className="oaui-center-head">
        <span>{ot('screen.workflows')}</span>
        <div className="oaui-subtabs" role="tablist">
          {(['runs', 'definitions'] as const).map((t) => (
            <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? 'on' : ''} data-wf-tab={t}
              onClick={() => router.replace(paths.workflows(ws, pid, { tab: t }), { scroll: false })}>{ot(`wf.tab.${t}` as OtKey)}</button>
          ))}
        </div>
        {manage && tab === 'definitions' && <button className="oaui-btn oaui-head-btn" data-new-workflow onClick={() => setCreating(true)}><Plus size={14} />{ot('wf.new')}</button>}
      </div>
      {tab === 'runs' ? (
        runs.isLoading ? <div className="oaui-skeleton" /> : (runs.data?.runs ?? []).length === 0 ? <div className="oaui-empty">{ot('wf.noRuns')}</div> : (
          <table className="oaui-table" data-runs>
            <thead><tr><th>{ot('wf.name')}</th><th>{ot('wbs.status')}</th><th>{ot('wf.current')}</th><th className="num">{ot('wf.returns')}</th><th>{ot('wf.startedBy')}</th><th>{ot('wf.startedAt')}</th></tr></thead>
            <tbody>
              {(runs.data?.runs ?? []).map((r) => (
                <tr key={r.id} className={sel === r.id ? 'sel' : ''} data-run={r.id} onClick={() => router.replace(paths.workflows(ws, pid, { sel: r.id }), { scroll: false })}>
                  <td>{r.name}</td>
                  <td data-run-status={r.status}><span className={`oaui-chip${r.status === 'failed' || r.status === 'aborted' ? ' danger' : r.status.startsWith('waiting') ? ' warn' : ''}`}>{ot(`wf.status.${r.status}` as OtKey)}</span></td>
                  <td>{r.current_step ?? '—'}</td>
                  <td className="oaui-mono num">{r.return_count} / {r.max_returns ?? '—'}</td>
                  <td>{r.started_by.replace(/^human:|^openagents:/, '')}</td>
                  <td className="oaui-mono">{stamp(r.started_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )
      ) : (
        <>
          {creating && <DefinitionForm pid={pid} onClose={() => setCreating(false)} />}
          {defs.isLoading ? <div className="oaui-skeleton" /> : (defs.data?.workflows ?? []).length === 0 ? <div className="oaui-empty">{ot('wf.noDefs')}</div> : (
            <table className="oaui-table" data-defs>
              <thead><tr><th>{ot('wf.name')}</th><th>{ot('wf.steps')}</th><th className="num">{ot('docs.version')}</th><th /></tr></thead>
              <tbody>
                {(defs.data?.workflows ?? []).map((d) => (
                  <tr key={d.id} data-def={d.id}>
                    <td>{d.name}{d.description && <div className="oaui-muted oaui-snippet">{d.description}</div>}</td>
                    <td className="oaui-muted">{d.steps.map((s) => `${s.title || s.key}${s.requires_approval ? '（承認）' : ''}`).join(' → ')}</td>
                    <td className="oaui-mono num">v{d.version}</td>
                    <td>
                      {manage && <button className="oaui-btn small" data-start-run={d.id} onClick={() => start(d.id)}>{ot('wf.start')}</button>}
                      {manage && <button className="oaui-link danger" onClick={async () => {
                        if (!window.confirm(ot('wf.archiveConfirm'))) return;
                        try { await archiveWorkflow(d.id); void qc.invalidateQueries({ queryKey: qk.project(scope, pid) }); }
                        catch (e) { toast.error(ot('dialog.failed', { why: errorText(e) })); }
                      }}>{ot('docs.archive')}</button>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </div>
  );
}

function DefinitionForm({ pid, onClose }: { pid: string; onClose: () => void }) {
  const { scope } = useShell();
  const qc = useQueryClient();
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [maxReturns, setMaxReturns] = useState('3');
  const [steps, setSteps] = useState<WfStepSpec[]>([{ key: 'step1', title: '', phase: 'implementation', requires_approval: false }]);
  const [busy, setBusy] = useState(false);
  const set = (i: number, patch: Partial<WfStepSpec>) => setSteps((s) => s.map((x, j) => (j === i ? { ...x, ...patch } : x)));
  const submit = async () => {
    if (!name.trim() || busy || steps.some((s) => !s.key.trim())) return;
    setBusy(true);
    try {
      await createWorkflow(pid, { name: name.trim(), description: description.trim() || undefined, max_returns: parseInt(maxReturns, 10) || 3,
        steps: steps.map((s) => ({ ...s, key: s.key.trim(), title: s.title?.trim() || undefined })) });
      void qc.invalidateQueries({ queryKey: qk.project(scope, pid) });
      onClose();
    } catch (e) { toast.error(ot('dialog.failed', { why: errorText(e) })); } finally { setBusy(false); }
  };
  return (
    <div className="oaui-editor" data-def-form>
      <div className="oaui-field-row">
        <label className="oaui-field">{ot('wf.name')}<input className="oaui-input" value={name} onChange={(e) => setName(e.target.value)} name="name" autoComplete="off" data-1p-ignore data-lpignore="true" /></label>
        <label className="oaui-field">{ot('wf.maxReturns')}<input className="oaui-input" inputMode="numeric" value={maxReturns} onChange={(e) => setMaxReturns(e.target.value.replace(/\D/g, ''))} name="max_returns" /></label>
      </div>
      <label className="oaui-field">{ot('wf.description')}<input className="oaui-input" value={description} onChange={(e) => setDescription(e.target.value)} name="description" /></label>
      <table className="oaui-table">
        <thead><tr><th>{ot('wf.key')}</th><th>{ot('docs.title')}</th><th>{ot('team.phase')}</th><th>{ot('wf.needsApproval')}</th><th /></tr></thead>
        <tbody>
          {steps.map((s, i) => (
            <tr key={i} data-step-row={i}>
              <td><input className="oaui-input" value={s.key} onChange={(e) => set(i, { key: e.target.value })} name={`key-${i}`} /></td>
              <td><input className="oaui-input" value={s.title ?? ''} onChange={(e) => set(i, { title: e.target.value })} name={`title-${i}`} /></td>
              <td><select className="oaui-select" value={s.phase} onChange={(e) => set(i, { phase: e.target.value })} name={`phase-${i}`}>
                {PHASES.map((p) => <option key={p} value={p}>{ot(`phase.${p}` as OtKey)}</option>)}
              </select></td>
              <td><input type="checkbox" checked={!!s.requires_approval} onChange={(e) => set(i, { requires_approval: e.target.checked })} name={`approval-${i}`} /></td>
              <td>{steps.length > 1 && <button className="oaui-link danger" onClick={() => setSteps((x) => x.filter((_, j) => j !== i))}>×</button>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <button className="oaui-link" data-add-step onClick={() => setSteps((x) => [...x, { key: `step${x.length + 1}`, title: '', phase: 'implementation', requires_approval: false }])}>{ot('wf.addStep')}</button>
      <div className="oaui-dialog-foot">
        <button className="oaui-link" onClick={onClose}>{ot('dialog.cancel')}</button>
        <button className="oaui-btn" disabled={busy || !name.trim()} onClick={submit} data-submit>{ot('docs.create')}</button>
      </div>
    </div>
  );
}

function Gate({ approvalId, onDone, assignee }: { approvalId: string; onDone: () => void; assignee?: string | null }) {
  const ap = useApproval(approvalId);
  const { me } = useShell();
  // U9: the step's own assignee does not approve its gate (the server refuses it too)
  const own = !!assignee && !!me.email && assignee.toLowerCase() === me.email.toLowerCase();
  const [busy, setBusy] = useState(false);
  const a = ap.data;
  if (!a || a.status !== 'pending') return null;
  const decide = async (d: 'approve' | 'reject') => {
    const note = d === 'reject' ? window.prompt(ot('wf.rejectWhy')) : undefined;
    if (d === 'reject' && note === null) return;
    setBusy(true);
    try { await decideApproval(approvalId, d, note || undefined); onDone(); }
    catch (e) { toast.error(ot('dialog.failed', { why: errorText(e) })); } finally { setBusy(false); }
  };
  if (own) return <div className="oaui-gate-box" data-gate-box data-self-gate><p>{ot('wf.gateWaiting')}</p><p className="oaui-muted">{ot('reason.self_gate')}</p></div>;
  return (
    <div className="oaui-gate-box" data-gate-box>
      <p>{ot('wf.gateWaiting')}</p>
      <div className="oaui-panel-actions">
        <button className="oaui-btn small" disabled={busy} data-gate="approve" onClick={() => decide('approve')}>{ot('wf.approve')}</button>
        <button className="oaui-link danger" disabled={busy} data-gate="reject" onClick={() => decide('reject')}>{ot('wf.reject')}</button>
      </div>
    </div>
  );
}

/** Right panel: one run. */
export function RunPanel({ pid }: { pid: string }) {
  const { ws, scope } = useShell();
  const qc = useQueryClient();
  const sel = useSearchParams().get('sel');
  const poll = useFallbackInterval(10_000);
  const q = useQuery({ queryKey: qk.run(scope, pid, sel || ''), queryFn: () => getRun(sel as string), enabled: !!sel, refetchInterval: poll });
  const [busy, setBusy] = useState(false);
  const run = q.data?.run;
  if (!run) return <div className="oaui-panel-body">{q.isError ? <p className="oaui-muted">{ot('screen.notFound')}</p> : <div className="oaui-skeleton" />}</div>;
  const manage = !!q.data?.can_manage;
  const live = ['running', 'waiting_approval', 'waiting_assignee'].includes(run.status);
  const cur = run.steps?.find((s) => s.key === run.current_step);
  const refresh = () => { void qc.invalidateQueries({ queryKey: qk.project(scope, pid) }); void qc.invalidateQueries({ queryKey: [...qk.all(scope), 'approval'] }); };
  const act = async (a: 'advance' | 'abort' | 'return' | 'skip') => {
    let body: { reason?: string; to_step?: string; key?: string } = {};
    if (a === 'return') {
      const to = window.prompt(ot('wf.returnTo', { steps: (run.steps ?? []).map((s) => s.key).join(', ') }));
      if (!to) return;
      const reason = window.prompt(ot('wf.reason'));
      if (!reason) return;
      body = { to_step: to.trim(), reason };
    } else if (a === 'skip' || a === 'abort') {
      const reason = window.prompt(ot('wf.reason'));
      if (reason === null || (a === 'skip' && !reason)) return;
      body = { reason: reason || undefined, key: run.current_step || '' };
    }
    setBusy(true);
    try { await runAct(run.id, a, body); refresh(); }
    catch (e) { toast.error(ot('dialog.failed', { why: errorText(e) })); } finally { setBusy(false); }
  };
  return (
    <div className="oaui-panel-body" data-run-panel={run.id}>
      <p className="oaui-panel-title">{run.name}</p>
      <p className="oaui-muted">{ot(`wf.status.${run.status}` as OtKey)} ・ {ot('wf.returns')} {run.return_count} / {run.max_returns ?? '—'}</p>
      <ol className="oaui-steps" aria-label={ot('wf.steps')}>
        {stepStates(run).map((s) => (
          <li key={s.key} className={s.state} data-step={s.key} data-step-state={s.state} aria-current={s.state === 'now' ? 'step' : undefined}>
            <span>{s.title}</span>{s.approval && <span className="oaui-chip">{ot('wf.approvalChip')}</span>}
            <span className="oaui-muted">{ot(`wf.stepState.${s.state}` as OtKey)}</span>
          </li>
        ))}
      </ol>
      {cur?.state?.task && (
        <p data-step-task>
          <Link href={paths.task(ws, pid, cur.state.task.id)}>{cur.state.task.title}</Link>
          <span className="oaui-muted"> ・ {label('status', cur.state.task.status)}{cur.state.task.assignee ? ` ・ ${cur.state.task.assignee}` : ''}</span>
        </p>
      )}
      {cur?.state?.approval?.status === 'pending' && <Gate approvalId={cur.state.approval.id} onDone={refresh} assignee={cur.state.task?.assignee} />}
      {manage && live && (
        <>
          <h3 className="oaui-cat">{ot('detail.actions')}</h3>
          <div className="oaui-panel-actions">
            <button className="oaui-btn small" disabled={busy} data-run-act="advance" onClick={() => act('advance')}>{ot('wf.advance')}</button>
            <button className="oaui-link" disabled={busy} data-run-act="return" onClick={() => act('return')}>{ot('wf.return')}</button>
            {cur && !cur.requires_approval && <button className="oaui-link" disabled={busy} data-run-act="skip" onClick={() => act('skip')}>{ot('wf.skip')}</button>}
            <button className="oaui-link danger" disabled={busy} data-run-act="abort" onClick={() => act('abort')}>{ot('wf.abort')}</button>
          </div>
        </>
      )}
      <h3 className="oaui-cat">{ot('wf.attempts')}</h3>
      <ul className="oaui-attempts">
        {(run.attempts ?? []).map((a) => (
          <li key={`${a.step_key}-${a.attempt}`} className="oaui-muted">
            <span className="oaui-mono">{a.step_key}#{a.attempt}</span> {ot(`wf.attempt.${a.status}` as OtKey)} ・ {stamp(a.started_at)}
          </li>
        ))}
      </ul>
    </div>
  );
}
