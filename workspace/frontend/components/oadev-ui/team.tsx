'use client';

/**
 * Team (spec U6 §4): the members, and the assignment table — phase × assignee
 * with its acceptance state. Selecting an assignment opens the right panel (B2)
 * with the actions the API lists for this caller (and nothing else).
 * Open-task counts are the task rows themselves (one source, U3-U4 §0).
 */
import { useRouter, useSearchParams } from 'next/navigation';
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Plus } from 'lucide-react';
import {
  addMember, assignmentAction, createAssignment, deleteAssignment, listAssignments, patchAssignment, removeMember,
} from '@/lib/oadev-ui/client';
import { ot, type OtKey } from '@/lib/oadev-ui/i18n';
import { qk } from '@/lib/oadev-ui/keys';
import { paths } from '@/lib/oadev-ui/routes';
import { age, label } from '@/lib/oadev-ui/tasks';
import { useFallbackInterval, useShell } from './shell-context';
import { useProjectDetail, useTasks } from './queries';
import { errorText } from './task-actions';
import { assignmentRows, PHASES } from '@/lib/oadev-ui/u6';

export { PHASES };

const OPEN = new Set(['requested', 'accepted', 'in_progress']);

export function useAssignments(pid: string) {
  const { scope } = useShell();
  const poll = useFallbackInterval(15_000);
  return useQuery({ queryKey: qk.assignments(scope, pid), queryFn: () => listAssignments(pid), refetchInterval: poll });
}

export function TeamScreen({ pid }: { pid: string }) {
  const { ws, scope } = useShell();
  const router = useRouter();
  const params = useSearchParams();
  const qc = useQueryClient();
  const sel = params.get('sel');
  const detail = useProjectDetail(pid);
  const tasks = useTasks(pid);
  const asg = useAssignments(pid);
  const [adding, setAdding] = useState<'member' | 'assignment' | null>(null);
  const members = detail.data?.members ?? [];
  const canEdit = !!detail.data?.can_edit;
  const openBy = new Map<string, number>();
  for (const t of tasks.data ?? []) if (OPEN.has(t.status) && t.assignee?.member_id) openBy.set(t.assignee.member_id, (openBy.get(t.assignee.member_id) ?? 0) + 1);
  const rows = assignmentRows(asg.data?.phases ?? PHASES, asg.data?.assignments ?? []);
  const free = (asg.data?.phases ?? PHASES).filter((p) => !(asg.data?.assignments ?? []).some((a) => a.phase === p));
  return (
    <div className="oaui-screen" data-team>
      <div className="oaui-center-head">
        <span>{ot('screen.team')}</span>
        {canEdit && free.length > 0 && <button className="oaui-btn oaui-head-btn" data-add-assignment onClick={() => setAdding('assignment')}><Plus size={14} />{ot('team.addAssignment')}</button>}
      </div>
      <div className="oaui-team">
        {adding === 'assignment' && <AssignmentForm pid={pid} phases={free} onClose={() => setAdding(null)} />}
        <section>
          <h3 className="oaui-cat">{ot('team.assignments')}</h3>
          <table className="oaui-table" data-assignments>
            <thead><tr><th>{ot('team.phase')}</th><th>{ot('task.assignee')}</th><th>{ot('wbs.status')}</th><th>{ot('team.waiting')}</th><th>{ot('team.note')}</th></tr></thead>
            <tbody>
              {rows.map(({ phase, a }, i) => (
                <tr key={a?.id ?? `${phase}-${i}`} className={a && sel === a.id ? 'sel' : ''} data-assignment={a?.id} data-phase={phase}
                  onClick={() => a && router.replace(paths.team(ws, pid, { sel: a.id }), { scroll: false })}>
                  <td>{ot(`phase.${phase}` as OtKey)}</td>
                  <td>{a?.assignee?.ref ?? <span className="oaui-muted">{ot('team.unassigned')}</span>}</td>
                  <td data-assignment-status={a?.status}>
                    {a ? label('status', a.status) : ''}
                    {a?.stalled && <span className="oaui-chip warn">{ot('board.stalled')}</span>}
                  </td>
                  <td className="oaui-mono">{a ? age(a.last_transition_at ?? a.requested_at) : ''}</td>
                  <td className="oaui-muted oaui-ellipsis">{a?.decline_reason ? `${ot('team.declined')}: ${a.decline_reason}` : a?.note ?? ''}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
        <section>
          <h3 className="oaui-cat">
            {ot('team.members')}
            {canEdit && <button className="oaui-link" data-add-member onClick={() => setAdding('member')}>{ot('team.addMember')}</button>}
          </h3>
          {adding === 'member' && <MemberForm pid={pid} onClose={() => setAdding(null)} />}
          <table className="oaui-table" data-members>
            <thead><tr><th>{ot('team.name')}</th><th>{ot('team.kind')}</th><th>{ot('team.role')}</th><th className="num">{ot('team.openTasks')}</th><th /></tr></thead>
            <tbody>
              {members.map((m) => (
                <tr key={m.id} data-member={m.ref}>
                  <td>{m.display_name || m.ref}</td>
                  <td>{ot(m.kind === 'agent' ? 'team.agent' : 'team.human')}</td>
                  <td>{m.role === 'owner' ? 'owner' : 'member'}</td>
                  <td className="oaui-mono num">{openBy.get(m.id) ?? 0}</td>
                  <td>{canEdit && m.role !== 'owner' && (
                    <button className="oaui-link danger" onClick={async () => {
                      if (!window.confirm(ot('team.removeConfirm', { name: m.ref }))) return;
                      try { await removeMember(pid, m.kind, m.ref); void qc.invalidateQueries({ queryKey: qk.project(scope, pid) }); }
                      catch (e) { toast.error(ot('dialog.failed', { why: errorText(e) })); }
                    }}>{ot('team.remove')}</button>
                  )}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>
    </div>
  );
}

function AssignmentForm({ pid, phases, onClose }: { pid: string; phases: readonly string[]; onClose: () => void }) {
  const { scope } = useShell();
  const qc = useQueryClient();
  const members = useProjectDetail(pid).data?.members ?? [];
  const [phase, setPhase] = useState<string>(phases[0] ?? PHASES[0]);
  const [member, setMember] = useState('');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (!member || busy) return;
    setBusy(true);
    try {
      await createAssignment(pid, { phase, member_id: member, note: note.trim() || undefined });
      void qc.invalidateQueries({ queryKey: qk.project(scope, pid) });
      onClose();
    } catch (e) { toast.error(ot('dialog.failed', { why: errorText(e) })); } finally { setBusy(false); }
  };
  return (
    <div className="oaui-editor" data-assignment-form>
      <div className="oaui-field-row">
        <label className="oaui-field">{ot('team.phase')}
          <select className="oaui-select" value={phase} onChange={(e) => setPhase(e.target.value)} name="phase">
            {phases.map((p) => <option key={p} value={p}>{ot(`phase.${p}` as OtKey)}</option>)}
          </select>
        </label>
        <label className="oaui-field">{ot('task.assignee')}
          <select className="oaui-select" value={member} onChange={(e) => setMember(e.target.value)} name="member">
            <option value="">—</option>
            {members.map((m) => <option key={m.id} value={m.id}>{m.ref}</option>)}
          </select>
        </label>
      </div>
      <label className="oaui-field">{ot('team.note')}<input className="oaui-input" value={note} onChange={(e) => setNote(e.target.value)} name="note" /></label>
      <div className="oaui-dialog-foot">
        <button className="oaui-link" onClick={onClose}>{ot('dialog.cancel')}</button>
        <button className="oaui-btn" disabled={busy || !member} onClick={submit} data-submit>{ot('team.request')}</button>
      </div>
    </div>
  );
}

function MemberForm({ pid, onClose }: { pid: string; onClose: () => void }) {
  const { scope } = useShell();
  const qc = useQueryClient();
  const [kind, setKind] = useState<'human' | 'agent'>('agent');
  const [ref, setRef] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (!ref.trim() || busy) return;
    setBusy(true);
    try { await addMember(pid, { kind, ref: ref.trim() }); void qc.invalidateQueries({ queryKey: qk.project(scope, pid) }); onClose(); }
    catch (e) { toast.error(ot('dialog.failed', { why: errorText(e) })); } finally { setBusy(false); }
  };
  return (
    <div className="oaui-editor" data-member-form>
      <div className="oaui-field-row">
        <label className="oaui-field">{ot('team.kind')}
          <select className="oaui-select" value={kind} onChange={(e) => setKind(e.target.value as 'human' | 'agent')} name="kind">
            <option value="agent">{ot('team.agent')}</option><option value="human">{ot('team.human')}</option>
          </select>
        </label>
        <label className="oaui-field">{ot(kind === 'agent' ? 'team.agentName' : 'team.email')}<input className="oaui-input" value={ref} onChange={(e) => setRef(e.target.value)} name="ref" /></label>
      </div>
      <div className="oaui-dialog-foot">
        <button className="oaui-link" onClick={onClose}>{ot('dialog.cancel')}</button>
        <button className="oaui-btn" disabled={busy || !ref.trim()} onClick={submit} data-submit>{ot('team.add')}</button>
      </div>
    </div>
  );
}

const ACTION_ORDER = ['accept', 'start', 'complete', 'decline', 'rerequest', 'reopen', 'reassign', 'delete'];

/** Right panel: one assignment and the actions the API lists for this caller. */
export function AssignmentPanel({ pid }: { pid: string }) {
  const { ws, scope } = useShell();
  const router = useRouter();
  const qc = useQueryClient();
  const sel = useSearchParams().get('sel');
  const asg = useAssignments(pid);
  const members = useProjectDetail(pid).data?.members ?? [];
  const [busy, setBusy] = useState(false);
  const [to, setTo] = useState('');
  const a = asg.data?.assignments.find((x) => x.id === sel);
  if (!a) return <div className="oaui-panel-body">{asg.isLoading ? <div className="oaui-skeleton" /> : null}</div>;
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    try { await fn(); void qc.invalidateQueries({ queryKey: qk.project(scope, pid) }); }
    catch (e) { toast.error(ot('dialog.failed', { why: errorText(e) })); }
    finally { setBusy(false); }
  };
  const acts = ACTION_ORDER.filter((n) => a.actions.includes(n));
  return (
    <div className="oaui-panel-body" data-assignment-panel={a.id}>
      <p className="oaui-panel-title">{ot(`phase.${a.phase}` as OtKey)}</p>
      <table className="oaui-table oaui-kv">
        <tbody>
          <tr><th>{ot('task.assignee')}</th><td>{a.assignee?.ref ?? '—'}</td></tr>
          <tr><th>{ot('wbs.status')}</th><td data-panel-status={a.status}>{label('status', a.status)}</td></tr>
          <tr><th>{ot('team.waiting')}</th><td className="oaui-mono">{age(a.last_transition_at ?? a.requested_at) || '—'}</td></tr>
          {a.note && <tr><th>{ot('team.note')}</th><td>{a.note}</td></tr>}
          {a.decline_reason && <tr><th>{ot('team.declined')}</th><td>{a.decline_reason}</td></tr>}
        </tbody>
      </table>
      <h3 className="oaui-cat">{ot('detail.actions')}</h3>
      {acts.length === 0 ? <p className="oaui-muted">{ot('team.noActions')}</p> : (
        <div className="oaui-panel-actions">
          {acts.map((n) => n === 'reassign' ? (
            <span key={n} className="oaui-inline">
              <select className="oaui-select" value={to} onChange={(e) => setTo(e.target.value)} aria-label={label('action', 'reassign')} data-reassign-to>
                <option value="">{label('action', 'reassign')}…</option>
                {members.filter((m) => m.id !== a.assignee?.member_id).map((m) => <option key={m.id} value={m.id}>{m.ref}</option>)}
              </select>
              <button className="oaui-btn small" disabled={busy || !to} data-assignment-action="reassign"
                onClick={() => run(() => patchAssignment(pid, a.id, { member_id: to }))}>{ot('dialog.ok')}</button>
            </span>
          ) : (
            <button key={n} className={n === 'decline' || n === 'delete' ? 'oaui-link danger' : 'oaui-btn small'} disabled={busy} data-assignment-action={n}
              onClick={() => {
                if (n === 'delete') {
                  if (window.confirm(ot('team.deleteConfirm'))) void run(async () => { await deleteAssignment(pid, a.id); router.replace(paths.team(ws, pid)); });
                  return;
                }
                if (n === 'decline') {
                  const why = window.prompt(ot('team.declineWhy'));
                  if (why === null) return;
                  void run(() => assignmentAction(pid, a.id, n, why.trim() || undefined));
                  return;
                }
                void run(() => assignmentAction(pid, a.id, n));
              }}>{label('action', n)}</button>
          ))}
        </div>
      )}
    </div>
  );
}
