'use client';

// OAdev fork — prototype 4: the task list on the project detail page (minimal; T9 polishes it).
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
  type AssignmentTransition, type ProjectMember, type ProjectTask, type TaskPage,
} from '@/lib/oadev/projects-api';

const selectClass = 'h-9 rounded-md border bg-background px-2 text-sm disabled:opacity-50';
const TRANSITIONS: AssignmentTransition[] = ['accept', 'decline', 'start', 'complete', 'rerequest', 'reopen'];

function memberLabel(m: ProjectMember): string {
  return m.kind === 'human' ? (m.display_name ? `${m.display_name} <${m.ref}>` : m.ref) : m.ref;
}

export function TasksCard({
  network, projectId, members,
}: {
  network: string;
  projectId: string;
  members: ProjectMember[];
}) {
  const t = useT();
  const api = useMemo(() => createProjectsApi(network), [network]);
  const [page, setPage] = useState<TaskPage | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState('');
  const [title, setTitle] = useState('');
  const [memberId, setMemberId] = useState('');
  const [phase, setPhase] = useState('');

  const load = useCallback(async () => {
    try {
      setPage(await api.listTasks(projectId, { status: status || undefined }));
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }, [api, projectId, status]);

  useEffect(() => { void load(); }, [load]);

  const run = async (action: () => Promise<unknown>, after?: () => void) => {
    setBusy(true);
    try {
      await action();
      after?.();
      await load();
    } catch (e) {
      toast.error(apiErrorMessage(e) || t('projects.saveFailed'));
    } finally {
      setBusy(false);
    }
  };

  const transition = (task: ProjectTask, action: AssignmentTransition) => {
    const reason = action === 'decline' ? window.prompt(t('projects.assignments.declineReason')) ?? undefined : undefined;
    void run(() => api.actOnTask(projectId, task.id, action, reason));
  };

  return (
    <SettingsCard title={t('projects.tasks.title')} description={t('projects.tasks.description')}>
      <div className="mb-3 flex items-center gap-2">
        <select aria-label={t('projects.assignments.status')} className={selectClass} value={status}
                onChange={(e) => setStatus(e.target.value)}>
          <option value="">{t('projects.tasks.allStatuses')}</option>
          {(page?.statuses ?? []).map((s) => (
            <option key={s} value={s}>{t(`projects.assignments.statuses.${s}` as MessageKey)}</option>
          ))}
        </select>
        {page && <span className="text-xs text-muted-foreground">{t('projects.tasks.total', { count: page.total })}</span>}
      </div>
      {failed ? <p className="text-sm text-destructive">{t('projects.loadFailed')}</p>
        : !page ? <Spinner className="size-5 text-muted-foreground" />
          : page.tasks.length === 0 ? <p className="text-sm text-muted-foreground">{t('projects.tasks.empty')}</p>
            : (
              <ul className="flex flex-col divide-y" data-testid="project-tasks">
                {page.tasks.map((task) => (
                  <li key={task.id} className="flex flex-col gap-2 py-3" data-status={task.status}>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="min-w-0 flex-1 truncate font-medium">{task.title}</span>
                      {task.phase && (
                        <Badge variant="outline">{t(`projects.assignments.phases.${task.phase}` as MessageKey)}</Badge>
                      )}
                      <span className="text-sm text-muted-foreground">
                        {task.assignee?.ref || t('projects.tasks.unassigned')}
                      </span>
                      {task.stalled && <Badge variant="destructive">{t('projects.assignments.stalled')}</Badge>}
                      {task.remind_count > 0 && (
                        <span className="text-xs text-muted-foreground">
                          {t('projects.assignments.reminded', { count: task.remind_count })}
                        </span>
                      )}
                      <Badge variant="secondary">{t(`projects.assignments.statuses.${task.status}` as MessageKey)}</Badge>
                    </div>
                    {task.note && <p className="text-xs text-muted-foreground">{task.note}</p>}
                    {task.actions.length > 0 && (
                      <div className="flex flex-wrap items-center gap-2">
                        {TRANSITIONS.filter((x) => task.actions.includes(x)).map((x) => (
                          <Button key={x} size="sm" variant={x === 'decline' ? 'outline' : 'secondary'} disabled={busy}
                                  onClick={() => transition(task, x)}>
                            {t(`projects.assignments.act.${x}` as MessageKey)}
                          </Button>
                        ))}
                        {task.actions.includes('delete') && (
                          <Button size="sm" variant="ghost" disabled={busy}
                                  onClick={() => run(() => api.deleteTask(projectId, task.id))}>
                            {t('projects.assignments.act.delete')}
                          </Button>
                        )}
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Input className="min-w-48 flex-1" value={title} placeholder={t('projects.tasks.newTitle')}
               aria-label={t('projects.tasks.newTitle')} onChange={(e) => setTitle(e.target.value)} />
        <select aria-label={t('projects.assignments.assignee')} className={selectClass} value={memberId}
                onChange={(e) => setMemberId(e.target.value)}>
          <option value="">{t('projects.assignments.pickMember')}</option>
          {members.map((m) => <option key={m.id} value={m.id}>{memberLabel(m)}</option>)}
        </select>
        <select aria-label={t('projects.assignments.phase')} className={selectClass} value={phase}
                onChange={(e) => setPhase(e.target.value)}>
          <option value="">{t('projects.assignments.phase')}</option>
          {(page?.phases ?? []).map((p) => (
            <option key={p} value={p}>{t(`projects.assignments.phases.${p}` as MessageKey)}</option>
          ))}
        </select>
        <Button disabled={busy || !title.trim() || !memberId}
                onClick={() => run(() => api.createTask(projectId, { title: title.trim(), member_id: memberId, phase: phase || undefined }),
                  () => { setTitle(''); setMemberId(''); setPhase(''); })}>
          {t('projects.tasks.create')}
        </Button>
      </div>
    </SettingsCard>
  );
}
