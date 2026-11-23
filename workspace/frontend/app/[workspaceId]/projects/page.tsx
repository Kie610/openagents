'use client';

// OAdev fork — projects list + create (prototype 1).
import { use, useCallback, useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { toast } from 'sonner';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Spinner } from '@/components/ui/spinner';
import { useAdminSettings } from '@/components/settings/admin-context';
import { SectionHeader } from '@/components/settings/section-chrome';
import { SettingsCard, SettingsRow } from '@/components/settings/settings-card';
import { useT } from '@/lib/i18n';
import { apiErrorMessage, createProjectsApi, type ProjectSummary } from '@/lib/oadev/projects-api';

export default function ProjectsPage({ params }: { params: Promise<{ workspaceId: string }> }) {
  const { workspaceId } = use(params);
  const t = useT();
  const { workspace, me } = useAdminSettings();
  const searchParams = useSearchParams();
  const urlToken = searchParams.get('token');
  const query = urlToken ? `?token=${encodeURIComponent(urlToken)}` : '';
  const api = useMemo(() => createProjectsApi(workspace.workspaceId), [workspace.workspaceId]);
  const canCreate = me.tokenAccess || (!!me.effectiveRole && me.effectiveRole !== 'viewer');

  const [projects, setProjects] = useState<ProjectSummary[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [name, setName] = useState('');
  const [codeLocation, setCodeLocation] = useState('');
  const [creating, setCreating] = useState(false);

  const load = useCallback(async () => {
    try {
      setProjects(await api.list());
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }, [api]);

  useEffect(() => { void load(); }, [load]);

  const create = async () => {
    if (!name.trim()) return;
    setCreating(true);
    try {
      await api.create(name.trim(), codeLocation.trim() || undefined);
      setName('');
      setCodeLocation('');
      toast.success(t('projects.created'));
      await load();
    } catch (e) {
      toast.error(apiErrorMessage(e) || t('projects.saveFailed'));
    } finally {
      setCreating(false);
    }
  };

  return (
    <div className="flex flex-col gap-6">
      <SectionHeader title={t('projects.title')} description={t('projects.description')} />

      <SettingsCard title={t('projects.title')}>
        {failed ? (
          <p className="text-sm text-destructive">{t('projects.loadFailed')}</p>
        ) : projects === null ? (
          <Spinner className="size-5 text-muted-foreground" />
        ) : projects.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t('projects.empty')}</p>
        ) : (
          <ul className="flex flex-col divide-y" data-testid="projects-list">
            {projects.map((p) => (
              <li key={p.id} className="flex items-center gap-3 py-3">
                <div className="min-w-0 flex-1">
                  <Link href={`/${workspaceId}/projects/${p.id}${query}`} className="font-medium hover:underline">
                    {p.name}
                  </Link>
                  <p className="truncate text-xs text-muted-foreground">
                    {t('projects.counts', { members: p.member_count ?? 0, channels: p.channel_count ?? 0 })}
                    {p.code_location ? ` · ${p.code_location}` : ''}
                  </p>
                </div>
                <Badge variant={p.status === 'active' ? 'secondary' : 'outline'}>
                  {p.status === 'active' ? t('projects.statusActive') : t('projects.statusArchived')}
                </Badge>
              </li>
            ))}
          </ul>
        )}
      </SettingsCard>

      {canCreate && (
        <SettingsCard
          title={t('projects.createTitle')}
          footer={
            <Button onClick={create} disabled={creating || !name.trim()}>
              {t('projects.create')}
            </Button>
          }
        >
          <SettingsRow label={t('projects.name')} htmlFor="project-name">
            <Input id="project-name" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />
          </SettingsRow>
          <SettingsRow label={t('projects.codeLocation')} htmlFor="project-code-location">
            <Input
              id="project-code-location"
              value={codeLocation}
              placeholder={t('projects.codeLocationPlaceholder')}
              onChange={(e) => setCodeLocation(e.target.value)}
            />
          </SettingsRow>
        </SettingsCard>
      )}
    </div>
  );
}
