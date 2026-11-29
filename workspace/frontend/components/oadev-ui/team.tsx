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
  addMember, assignmentAction, getMemberCandidates, type Candidate, createAssignment, deleteAssignment, listAssignments, patchAssignment, removeMember,
} from '@/lib/oadev-ui/client';
import { ot, type OtKey } from '@/lib/oadev-ui/i18n';
import { qk } from '@/lib/oadev-ui/keys';
import { paths } from '@/lib/oadev-ui/routes';
import { age, label } from '@/lib/oadev-ui/tasks';
import { useFallbackInterval, useShell } from './shell-context';
import { Skel } from './skel';
import { useProjectDetail, useTasks } from './queries';
import { errorText } from './task-actions';
import { assignmentRows, PHASES } from '@/lib/oadev-ui/u6';
import { machineLabel, pickerSuffix } from '@/lib/oadev-ui/u13';
import { OrgChart } from './org-chart';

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
  const tab = params.get('tab') === 'org' ? 'org' : 'members';   // U19: the organisation chart is a tab
  const detail = useProjectDetail(pid);
  const tasks = useTasks(pid);
  const asg = useAssignments(pid);
  const [adding, setAdding] = useState<'member' | 'assignment' | null>(null);
  const members = detail.data?.members ?? [];
  const cand = useQuery({ queryKey: [...qk.project(scope, pid), 'candidates'], queryFn: () => getMemberCandidates(pid), staleTime: 30_000 });
  const presenceByRef = new Map((cand.data?.agents ?? []).map((a) => [a.ref, presenceOf(a)] as const));
  // U13: which machine each agent runs on (外部・常駐 for a resident agent outside)
  const machineByRef = new Map((cand.data?.agents ?? []).map((a) => [a.ref, machineLabel(a)] as const));
  const machineOfMember = new Map(members.filter((m) => m.kind === 'agent').map((m) => [m.id, machineByRef.get(m.ref) ?? null] as const));
  const canEdit = !!detail.data?.can_edit;
  const openBy = new Map<string, number>();
  for (const t of tasks.data ?? []) if (OPEN.has(t.status) && t.assignee?.member_id) openBy.set(t.assignee.member_id, (openBy.get(t.assignee.member_id) ?? 0) + 1);
  const rows = assignmentRows(asg.data?.phases ?? PHASES, asg.data?.assignments ?? []);
  const free = (asg.data?.phases ?? PHASES).filter((p) => !(asg.data?.assignments ?? []).some((a) => a.phase === p));
  return (
    <div className="oaui-screen" data-team>
      <div className="oaui-center-head">
        <span>{ot('screen.team')}</span>
        <div className="oaui-subtabs" role="tablist" data-team-tabs>
          {(['members', 'org'] as const).map((t) => (
            <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? 'on' : ''} data-team-tab={t}
              onClick={() => router.replace(paths.team(ws, pid, { tab: t }), { scroll: false })}>{ot(t === 'org' ? 'team.tabOrg' : 'team.tabMembers')}</button>
          ))}
        </div>
        {tab === 'members' && canEdit && free.length > 0 && <button className="oaui-btn oaui-head-btn" data-add-assignment onClick={() => setAdding('assignment')}><Plus size={14} />{ot('team.addAssignment')}</button>}
      </div>
      {tab === 'org' ? <div className="oaui-team"><OrgChart pid={pid} /></div> : (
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
                  <td>{a?.assignee ? a.assignee.display_name || a.assignee.ref : <span className="oaui-muted">{ot('team.unassigned')}</span>}
                    {a?.assignee?.member_id && machineOfMember.get(a.assignee.member_id) && <span className="oaui-muted oaui-small oaui-machine-tag" data-assignee-machine>{machineOfMember.get(a.assignee.member_id)}</span>}</td>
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
            <thead><tr><th>{ot('team.name')}</th><th>{ot('team.kind')}</th><th>{ot('agents.machine')}</th><th>{ot('team.presence')}</th><th>{ot('team.role')}</th><th className="num">{ot('team.openTasks')}</th><th /></tr></thead>
            <tbody>
              {members.map((m) => (
                <tr key={m.id} data-member={m.ref}>
                  <td>{m.display_name || m.ref}</td>
                  <td>{ot(m.kind === 'agent' ? 'team.agent' : 'team.human')}</td>
                  <td data-member-machine={m.kind === 'agent' ? machineByRef.get(m.ref) ?? '' : undefined}>{m.kind === 'agent' ? machineByRef.get(m.ref) ?? '—' : '—'}</td>
                  <td data-member-presence={m.kind === 'agent' ? presenceByRef.get(m.ref) ?? '' : undefined}>{m.kind === 'agent' && presenceByRef.has(m.ref) ? ot(PRESENCE_LABEL[presenceByRef.get(m.ref)!]) : '—'}</td>
                  <td>{m.role === 'owner' ? 'owner' : 'member'}</td>
                  <td className="oaui-mono num">{openBy.get(m.id) ?? 0}</td>
                  <td>{canEdit && m.role !== 'owner' && (
                    <button className="oaui-link danger" onClick={async () => {
                      if (!window.confirm(ot('team.removeConfirm', { name: m.display_name || m.ref }))) return;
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
      )}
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
            {members.map((m) => <option key={m.id} value={m.id}>{m.display_name || m.ref}</option>)}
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

/** An agent's connection as shown: external (resident outside, no heartbeat) is neither connected nor 「未接続」. */
type Presence = 'online' | 'offline' | 'external';
const PRESENCE_LABEL: Record<Presence, OtKey> = { online: 'team.connected', offline: 'team.offline', external: 'team.external' };
function presenceOf(c: Candidate): Presence {
  return c.presence ?? (c.connected ? 'online' : 'offline');
}

/**
 * U9 B-5: members are chosen, not typed — the workspace's people and agents, with each agent's
 * connection state. An agent that is not connected can still be added (the form says it will not start).
 */
function MemberForm({ pid, onClose }: { pid: string; onClose: () => void }) {
  const { ws, scope } = useShell();
  const qc = useQueryClient();
  const c = useQuery({ queryKey: [...qk.project(scope, pid), 'candidates'], queryFn: () => getMemberCandidates(pid) });
  const [pick, setPick] = useState('');
  const [busy, setBusy] = useState(false);
  const people = (c.data?.people ?? []).filter((p) => !p.in_project);
  const agents = (c.data?.agents ?? []).filter((p) => !p.in_project);
  const chosen = [...people, ...agents].find((x) => `${x.kind}:${x.ref}` === pick);
  const submit = async () => {
    if (!chosen || busy) return;
    setBusy(true);
    try {
      await addMember(pid, { kind: chosen.kind, ref: chosen.ref });
      void qc.invalidateQueries({ queryKey: qk.project(scope, pid) });
      onClose();
    } catch (e) { toast.error(ot('dialog.failed', { why: errorText(e) })); } finally { setBusy(false); }
  };
  return (
    <div className="oaui-editor" data-member-form>
      <label className="oaui-field">{ot('team.pick')}
        {c.isLoading ? <Skel w="16em" h="2em" /> : (
          <select className="oaui-select" value={pick} onChange={(e) => setPick(e.target.value)} name="candidate" data-candidates>
            <option value="">—</option>
            {people.length > 0 && (
              <optgroup label={ot('team.human')}>
                {people.map((p) => <option key={p.ref} value={`human:${p.ref}`}>{p.display_name}</option>)}
              </optgroup>
            )}
            {agents.length > 0 && (
              <optgroup label={ot('team.agent')}>
                {agents.map((p) => <option key={p.ref} value={`agent:${p.ref}`} data-presence={presenceOf(p)}>{p.display_name}（{pickerSuffix(p, ot(PRESENCE_LABEL[presenceOf(p)]))}）</option>)}
              </optgroup>
            )}
          </select>
        )}
      </label>
      {chosen?.kind === 'agent' && presenceOf(chosen) === 'offline' && <p className="oaui-warn" data-offline-note>{ot('team.offlineAdd')}</p>}
      {chosen?.kind === 'agent' && presenceOf(chosen) === 'external' && <p className="oaui-muted" data-external-note>{ot('team.externalAdd')}</p>}
      {chosen?.kind === 'human' && <p className="oaui-muted">{chosen.ref}</p>}
      {!c.isLoading && people.length + agents.length === 0 && (
        <p className="oaui-muted" data-no-candidates>{ot('team.noCandidates')} <a className="oaui-link" href={`/${encodeURIComponent(ws)}/settings?legacy=1`}>{ot('team.register')}</a></p>
      )}
      <div className="oaui-dialog-foot">
        <button className="oaui-link" onClick={onClose}>{ot('dialog.cancel')}</button>
        <button className="oaui-btn" disabled={busy || !chosen} onClick={submit} data-submit>{ot('team.add')}</button>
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
          <tr><th>{ot('task.assignee')}</th><td>{a.assignee ? a.assignee.display_name || a.assignee.ref : '—'}{a.assignee?.display_name && a.assignee.ref !== a.assignee.display_name ? <span className="oaui-muted">（{a.assignee.ref}）</span> : null}</td></tr>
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
                {members.filter((m) => m.id !== a.assignee?.member_id).map((m) => <option key={m.id} value={m.id}>{m.display_name || m.ref}</option>)}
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
