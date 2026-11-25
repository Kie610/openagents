'use client';

// OAdev fork — project detail (prototype 1): details, members, channels, brief.
import { use, useCallback, useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { toast } from 'sonner';
import { ArrowLeft } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Spinner } from '@/components/ui/spinner';
import { useAdminSettings } from '@/components/settings/admin-context';
import { SectionHeader } from '@/components/settings/section-chrome';
import { SettingsCard, SettingsRow } from '@/components/settings/settings-card';
import { AssignmentsCard } from '@/components/oadev/assignments-card';
import { TasksCard } from '@/components/oadev/tasks-card';
import { useT } from '@/lib/i18n';
import {
  apiErrorMessage, createProjectsApi,
  type ProjectDetail, type ProjectRole, type ProjectStatus,
} from '@/lib/oadev/projects-api';

const selectClass = 'h-9 rounded-md border bg-background px-2 text-sm disabled:opacity-50';

export default function ProjectDetailPage({
  params,
}: {
  params: Promise<{ workspaceId: string; projectId: string }>;
}) {
  const { workspaceId, projectId } = use(params);
  const t = useT();
  const { workspace } = useAdminSettings();
  const searchParams = useSearchParams();
  const urlToken = searchParams.get('token');
  const query = urlToken ? `?token=${encodeURIComponent(urlToken)}` : '';
  const api = useMemo(() => createProjectsApi(workspace.workspaceId), [workspace.workspaceId]);

  const [project, setProject] = useState<ProjectDetail | null>(null);
  const [state, setState] = useState<'loading' | 'ready' | 'missing' | 'failed'>('loading');
  const [busy, setBusy] = useState(false);

  // Detail form
  const [name, setName] = useState('');
  const [codeLocation, setCodeLocation] = useState('');
  const [status, setStatus] = useState<ProjectStatus>('active');
  const [briefChannel, setBriefChannel] = useState('');
  // Add forms
  const [memberKind, setMemberKind] = useState<'human' | 'agent'>('human');
  const [memberRef, setMemberRef] = useState('');
  const [memberRole, setMemberRole] = useState<ProjectRole>('member');
  const [channelName, setChannelName] = useState('');

  const apply = useCallback((p: ProjectDetail) => {
    setProject(p);
    setName(p.name);
    setCodeLocation(p.code_location || '');
    setStatus(p.status);
    setBriefChannel(p.brief_channel || '');
    setState('ready');
  }, []);

  useEffect(() => {
    let cancelled = false;
    api.get(projectId)
      .then((p) => { if (!cancelled) apply(p); })
      .catch((e: unknown) => {
        if (cancelled) return;
        setState((e as { status?: number })?.status === 404 ? 'missing' : 'failed');
      });
    return () => { cancelled = true; };
  }, [api, projectId, apply]);

  const run = async (action: () => Promise<ProjectDetail>, after?: () => void) => {
    setBusy(true);
    try {
      apply(await action());
      after?.();
      toast.success(t('projects.saved'));
    } catch (e) {
      toast.error(apiErrorMessage(e) || t('projects.saveFailed'));
    } finally {
      setBusy(false);
    }
  };

  const back = (
    <Button variant="ghost" size="sm" asChild className="self-start text-muted-foreground">
      <Link href={`/${workspaceId}/projects${query}`}>
        <ArrowLeft data-icon="inline-start" />
        {t('projects.back')}
      </Link>
    </Button>
  );

  if (state !== 'ready' || !project) {
    return (
      <div className="flex flex-col gap-4">
        {back}
        {state === 'loading' ? <Spinner className="size-5 text-muted-foreground" />
          : <p className="text-sm text-muted-foreground">{t(state === 'missing' ? 'projects.notFound' : 'projects.loadFailed')}</p>}
      </div>
    );
  }

  const editable = project.can_edit;
  const detailsDirty = name.trim() !== project.name
    || codeLocation.trim() !== (project.code_location || '')
    || status !== project.status
    || briefChannel !== (project.brief_channel || '');

  const saveDetails = () => run(() => api.update(project.id, {
    name: name.trim(),
    code_location: codeLocation.trim(),
    status,
    brief_channel: briefChannel,
  }));

  const roleLabel = (role: ProjectRole) => t(role === 'owner' ? 'projects.roleOwner' : 'projects.roleMember');
  const brief = project.brief;

  return (
    <div className="flex flex-col gap-6" data-testid="project-detail">
      {back}
      <SectionHeader title={project.name} description={project.code_location || t('projects.description')} />
      {!editable && <p className="text-sm text-muted-foreground">{t('projects.readOnly')}</p>}

      <SettingsCard
        title={t('projects.details')}
        footer={editable && (
          <Button onClick={saveDetails} disabled={busy || !detailsDirty || !name.trim()}>{t('projects.save')}</Button>
        )}
      >
        <SettingsRow label={t('projects.name')} htmlFor="p-name">
          <Input id="p-name" value={name} maxLength={120} disabled={!editable} onChange={(e) => setName(e.target.value)} />
        </SettingsRow>
        <SettingsRow label={t('projects.codeLocation')} htmlFor="p-code">
          <Input id="p-code" value={codeLocation} disabled={!editable} placeholder={t('projects.codeLocationPlaceholder')}
                 onChange={(e) => setCodeLocation(e.target.value)} />
        </SettingsRow>
        <SettingsRow label={t('projects.status')} htmlFor="p-status">
          <select id="p-status" className={selectClass} value={status} disabled={!editable}
                  onChange={(e) => setStatus(e.target.value as ProjectStatus)}>
            <option value="active">{t('projects.statusActive')}</option>
            <option value="archived">{t('projects.statusArchived')}</option>
          </select>
        </SettingsRow>
        <SettingsRow label={t('projects.briefChannel')} htmlFor="p-brief">
          <select id="p-brief" className={selectClass} value={briefChannel} disabled={!editable}
                  onChange={(e) => setBriefChannel(e.target.value)}>
            <option value="">{t('projects.briefNone')}</option>
            {project.channels.map((c) => <option key={c.id} value={c.name}>{c.title || c.name}</option>)}
          </select>
        </SettingsRow>
      </SettingsCard>

      <SettingsCard title={t('projects.brief')} description={brief?.channel}>
        {!brief ? <p className="text-sm text-muted-foreground">{t('projects.briefNone')}</p>
          : !(brief.objective || brief.latest_result || brief.next_step || brief.open_questions?.length) ? (
            <p className="text-sm text-muted-foreground">{t('projects.briefEmpty')}</p>
          ) : (
            <dl className="grid gap-2 text-sm" data-testid="project-brief">
              {brief.objective && <><dt className="font-medium">{t('projects.briefObjective')}</dt><dd className="text-muted-foreground">{brief.objective}</dd></>}
              {brief.latest_result && <><dt className="font-medium">{t('projects.briefLatest')}</dt><dd className="text-muted-foreground">{brief.latest_result}</dd></>}
              {brief.next_step && <><dt className="font-medium">{t('projects.briefNext')}</dt><dd className="text-muted-foreground">{brief.next_step}</dd></>}
              {!!brief.open_questions?.length && (
                <><dt className="font-medium">{t('projects.briefQuestions')}</dt>
                  <dd><ul className="list-disc ps-5 text-muted-foreground">{brief.open_questions.map((q) => <li key={q}>{q}</li>)}</ul></dd></>
              )}
            </dl>
          )}
      </SettingsCard>

      {/* Prototype 2. Keyed on the member list so it reloads after member changes. */}
      <AssignmentsCard
        key={project.members.map((m) => m.id).join(',')}
        network={workspace.workspaceId}
        projectId={project.id}
        members={project.members}
        canEdit={editable}
      />

      {/* Prototype 4 */}
      <TasksCard
        key={`tasks:${project.members.map((m) => m.id).join(',')}`}
        network={workspace.workspaceId}
        projectId={project.id}
        members={project.members}
      />

      <SettingsCard title={t('projects.members')}>
        {project.members.length === 0 ? <p className="text-sm text-muted-foreground">{t('projects.noMembers')}</p> : (
          <ul className="flex flex-col divide-y" data-testid="project-members">
            {project.members.map((m) => (
              <li key={`${m.kind}:${m.ref}`} className="flex items-center gap-3 py-2">
                <Badge variant="outline">{t(m.kind === 'human' ? 'projects.memberKindHuman' : 'projects.memberKindAgent')}</Badge>
                <span className="min-w-0 flex-1 truncate text-sm">
                  {m.kind === 'human' ? (m.display_name ? `${m.display_name} <${m.ref}>` : m.ref) : m.ref}
                </span>
                <Badge variant={m.role === 'owner' ? 'secondary' : 'outline'}>{roleLabel(m.role)}</Badge>
                {editable && (
                  <Button variant="ghost" size="sm" disabled={busy}
                          onClick={() => run(() => api.removeMember(project.id, m.kind, m.kind === 'human' ? (m.user_id || m.ref) : m.ref))}>
                    {t('projects.remove')}
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
        {editable && (
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <select aria-label={t('projects.members')} className={selectClass} value={memberKind}
                    onChange={(e) => setMemberKind(e.target.value as 'human' | 'agent')}>
              <option value="human">{t('projects.memberKindHuman')}</option>
              <option value="agent">{t('projects.memberKindAgent')}</option>
            </select>
            <Input className="min-w-48 flex-1" value={memberRef} placeholder={t('projects.memberRef')}
                   aria-label={t('projects.memberRef')} onChange={(e) => setMemberRef(e.target.value)} />
            <select aria-label={t('projects.roleMember')} className={selectClass} value={memberRole}
                    onChange={(e) => setMemberRole(e.target.value as ProjectRole)}>
              <option value="member">{t('projects.roleMember')}</option>
              <option value="owner">{t('projects.roleOwner')}</option>
            </select>
            <Button disabled={busy || !memberRef.trim()}
                    onClick={() => run(() => api.addMember(project.id, memberKind, memberRef.trim(), memberRole), () => setMemberRef(''))}>
              {t('projects.add')}
            </Button>
          </div>
        )}
      </SettingsCard>

      <SettingsCard title={t('projects.channels')}>
        {project.channels.length === 0 ? <p className="text-sm text-muted-foreground">{t('projects.noChannels')}</p> : (
          <ul className="flex flex-col divide-y" data-testid="project-channels">
            {project.channels.map((c) => (
              <li key={c.id} className="flex items-center gap-3 py-2">
                <Link href={`/${workspaceId}/threads/${encodeURIComponent(c.name)}${query}`} className="min-w-0 flex-1 truncate text-sm hover:underline">
                  {c.title || c.name}
                  {c.title && c.title !== c.name && <span className="ms-2 text-xs text-muted-foreground">{c.name}</span>}
                </Link>
                {editable && (
                  <Button variant="ghost" size="sm" disabled={busy} onClick={() => run(() => api.unlinkChannel(project.id, c.name))}>
                    {t('projects.unlink')}
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
        {editable && (
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <Input className="min-w-48 flex-1" value={channelName} placeholder={t('projects.channelName')}
                   aria-label={t('projects.channelName')} onChange={(e) => setChannelName(e.target.value)} />
            <Button disabled={busy || !channelName.trim()}
                    onClick={() => run(() => api.linkChannel(project.id, channelName.trim()), () => setChannelName(''))}>
              {t('projects.link')}
            </Button>
          </div>
        )}
      </SettingsCard>
    </div>
  );
}
