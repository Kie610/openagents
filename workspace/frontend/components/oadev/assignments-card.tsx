'use client';

// OAdev fork — prototype 2: the assignment table on the project detail page.
// The server decides which buttons a caller gets (`actions`); this only renders them.
import { useCallback, useEffect, useMemo, useState } from 'react';
import { toast } from 'sonner';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Spinner } from '@/components/ui/spinner';
import { SettingsCard } from '@/components/settings/settings-card';
import { useT, type MessageKey } from '@/lib/i18n';
import {
  apiErrorMessage, createProjectsApi,
  type Assignment, type AssignmentStatus, type AssignmentTable, type AssignmentTransition, type ProjectMember,
} from '@/lib/oadev/projects-api';

const selectClass = 'h-9 rounded-md border bg-background px-2 text-sm disabled:opacity-50';
const TRANSITIONS: AssignmentTransition[] = ['accept', 'decline', 'start', 'complete', 'rerequest', 'reopen'];

const STATUS_VARIANT: Record<AssignmentStatus, 'default' | 'secondary' | 'outline' | 'destructive'> = {
  requested: 'outline',
  accepted: 'secondary',
  declined: 'destructive',
  in_progress: 'default',
  done: 'secondary',
};

/** "5m" / "3h" / "2d" since an ISO timestamp — enough to spot a stalled row. */
function elapsed(iso: string | null): string {
  if (!iso) return '';
  const ms = Date.now() - new Date(iso).getTime();
  if (!Number.isFinite(ms) || ms < 0) return '';
  const m = Math.floor(ms / 60000);
  if (m < 60) return `${m}m`;
  const h = Math.floor(m / 60);
  return h < 48 ? `${h}h` : `${Math.floor(h / 24)}d`;
}

function memberLabel(m: ProjectMember): string {
  return m.kind === 'human' ? (m.display_name ? `${m.display_name} <${m.ref}>` : m.ref) : m.ref;
}

export function AssignmentsCard({
  network, projectId, members, canEdit,
}: {
  network: string;
  projectId: string;
  members: ProjectMember[];
  canEdit: boolean;
}) {
  const t = useT();
  const api = useMemo(() => createProjectsApi(network), [network]);
  const [table, setTable] = useState<AssignmentTable | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [phase, setPhase] = useState('');
  const [memberId, setMemberId] = useState('');
  const [note, setNote] = useState('');
  const [reassignTo, setReassignTo] = useState<Record<string, string>>({});

  const phaseLabel = (p: string) => t(`projects.assignments.phases.${p}` as MessageKey);

  const load = useCallback(async () => {
    try {
      setTable(await api.listAssignments(projectId));
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }, [api, projectId]);

  useEffect(() => { void load(); }, [load]);

  const run = async (action: () => Promise<AssignmentTable>, after?: () => void) => {
    setBusy(true);
    try {
      setTable(await action());
      after?.();
    } catch (e) {
      toast.error(apiErrorMessage(e) || t('projects.saveFailed'));
    } finally {
      setBusy(false);
    }
  };

  const transition = (a: Assignment, action: AssignmentTransition) => {
    const reason = action === 'decline' ? window.prompt(t('projects.assignments.declineReason')) ?? undefined : undefined;
    void run(() => api.actOnAssignment(projectId, a.id, action, reason));
  };

  const freePhases = (table?.phases ?? []).filter((p) => !table?.assignments.some((a) => a.phase === p));

  return (
    <SettingsCard title={t('projects.assignments.title')} description={t('projects.assignments.description')}>
      {failed ? <p className="text-sm text-destructive">{t('projects.loadFailed')}</p>
        : !table ? <Spinner className="size-5 text-muted-foreground" />
          : table.assignments.length === 0 ? <p className="text-sm text-muted-foreground">{t('projects.assignments.empty')}</p>
            : (
              <ul className="flex flex-col divide-y" data-testid="project-assignments">
                {table.assignments.map((a) => (
                  <li key={a.id} className="flex flex-col gap-2 py-3" data-status={a.status}>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="w-28 shrink-0 font-medium">{phaseLabel(a.phase)}</span>
                      <span className="min-w-0 flex-1 truncate text-sm">
                        {a.assignee.display_name ? `${a.assignee.display_name} <${a.assignee.ref}>` : a.assignee.ref}
                        {a.assignee.kind === 'agent' && (
                          <span className="ms-2 text-xs text-muted-foreground">
                            {[a.assignee.agent_type, a.assignee.model || t('projects.assignments.modelDefault')].filter(Boolean).join(' · ')}
                            {a.assignee.removed && ` · ${t('projects.assignments.removedAgent')}`}
                          </span>
                        )}
                      </span>
                      {a.stalled && <Badge variant="destructive">{t('projects.assignments.stalled')}</Badge>}
                      {a.remind_count > 0 && (
                        <span className="text-xs text-muted-foreground" title={a.last_reminded_at || ''}>
                          {t('projects.assignments.reminded', { count: a.remind_count })}
                          {a.escalated_at && ` · ${t('projects.assignments.escalated')}`}
                        </span>
                      )}
                      <Badge variant={STATUS_VARIANT[a.status]}>{t(`projects.assignments.statuses.${a.status}` as MessageKey)}</Badge>
                      <span className="w-12 text-end text-xs text-muted-foreground" title={a.last_transition_at || ''}>
                        {elapsed(a.last_transition_at)}
                      </span>
                    </div>
                    {(a.note || a.decline_reason) && (
                      <p className="text-xs text-muted-foreground">
                        {a.note}
                        {a.decline_reason && ` (${t('projects.assignments.declineReason')}: ${a.decline_reason})`}
                      </p>
                    )}
                    {a.actions.length > 0 && (
                      <div className="flex flex-wrap items-center gap-2">
                        {TRANSITIONS.filter((x) => a.actions.includes(x)).map((x) => (
                          <Button key={x} size="sm" variant={x === 'decline' ? 'outline' : 'secondary'} disabled={busy}
                                  onClick={() => transition(a, x)}>
                            {t(`projects.assignments.act.${x}` as MessageKey)}
                          </Button>
                        ))}
                        {a.actions.includes('reassign') && (
                          <>
                            <select aria-label={t('projects.assignments.act.reassign')} className={selectClass}
                                    value={reassignTo[a.id] ?? ''} disabled={busy}
                                    onChange={(e) => setReassignTo((s) => ({ ...s, [a.id]: e.target.value }))}>
                              <option value="">{t('projects.assignments.pickMember')}</option>
                              {members.filter((m) => m.id !== a.assignee.member_id)
                                .map((m) => <option key={m.id} value={m.id}>{memberLabel(m)}</option>)}
                            </select>
                            <Button size="sm" variant="outline" disabled={busy || !reassignTo[a.id]}
                                    onClick={() => run(() => api.updateAssignment(projectId, a.id, { member_id: reassignTo[a.id] }),
                                      () => setReassignTo((s) => ({ ...s, [a.id]: '' })))}>
                              {t('projects.assignments.act.reassign')}
                            </Button>
                          </>
                        )}
                        {a.actions.includes('delete') && (
                          <Button size="sm" variant="ghost" disabled={busy}
                                  onClick={() => run(() => api.deleteAssignment(projectId, a.id))}>
                            {t('projects.assignments.act.delete')}
                          </Button>
                        )}
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )}
      {canEdit && table && freePhases.length > 0 && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <select aria-label={t('projects.assignments.phase')} className={selectClass} value={phase}
                  onChange={(e) => setPhase(e.target.value)}>
            <option value="">{t('projects.assignments.phase')}</option>
            {freePhases.map((p) => <option key={p} value={p}>{phaseLabel(p)}</option>)}
          </select>
          <select aria-label={t('projects.assignments.assignee')} className={selectClass} value={memberId}
                  onChange={(e) => setMemberId(e.target.value)}>
            <option value="">{t('projects.assignments.pickMember')}</option>
            {members.map((m) => <option key={m.id} value={m.id}>{memberLabel(m)}</option>)}
          </select>
          <Input className="min-w-40 flex-1" value={note} placeholder={t('projects.assignments.note')}
                 aria-label={t('projects.assignments.note')} onChange={(e) => setNote(e.target.value)} />
          <Button disabled={busy || !phase || !memberId}
                  onClick={() => run(() => api.createAssignment(projectId, phase, memberId, note.trim() || undefined),
                    () => { setPhase(''); setMemberId(''); setNote(''); })}>
            {t('projects.assignments.create')}
          </Button>
        </div>
      )}
    </SettingsCard>
  );
}
