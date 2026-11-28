'use client';

/**
 * U12: the legacy settings sections, hosted in the new UI's settings (Kie 2026-11-28: every legacy setting
 * comes along, on the backend APIs it already uses).
 *
 * The legacy pages need only one slim context (AdminSettingsContext: the workspace record, the caller's role,
 * the workspace token) — not the legacy WorkspaceProvider — so they run here unchanged. Around them:
 * - I18nOverlay: the screens read Japanese (lib/oadev-ui/legacy-ja.ts), else the old text
 * - .oaui-legacy-host: their shadcn colour variables mapped onto the U11 lightness ladder
 */
import { useCallback, useMemo, type ComponentType } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { AdminSettingsContext, canAccessSettingsSection, type AdminSettingsValue } from '@/components/settings/admin-context';
import { workspaceApi } from '@/lib/api';
import { I18nOverlay } from '@/lib/i18n';
import { ot } from '@/lib/oadev-ui/i18n';
import { qk } from '@/lib/oadev-ui/keys';
import { LEGACY_JA_ALL } from '@/lib/oadev-ui/legacy-ja';
import type { LegacySettingsSection } from '@/lib/oadev-ui/routes';
import { useShell } from './shell-context';
import MembersPage from '@/app/[workspaceId]/settings/members/page';
import SecurityPage from '@/app/[workspaceId]/settings/security/page';
import GeneralPage from '@/app/[workspaceId]/settings/general/page';
import ApprovalsPage from '@/app/[workspaceId]/settings/approvals/page';
import PrivateThreadsPage from '@/app/[workspaceId]/settings/private-threads/page';
import DevicesPage from '@/app/[workspaceId]/settings/devices/page';
import ModelAccessPage from '@/app/[workspaceId]/settings/model-access/page';
import IntegrationsPage from '@/app/[workspaceId]/settings/integrations/page';
import ProfilePage from '@/app/[workspaceId]/settings/profile/page';
import PreferencesPage from '@/app/[workspaceId]/settings/preferences/page';
import ConnectedAppsPage from '@/app/[workspaceId]/settings/connected-apps/page';

const PAGES: Record<LegacySettingsSection, ComponentType> = {
  members: MembersPage,
  security: SecurityPage,
  general: GeneralPage,
  approvals: ApprovalsPage,
  'private-threads': PrivateThreadsPage,
  devices: DevicesPage,
  'model-access': ModelAccessPage,
  integrations: IntegrationsPage,
  profile: ProfilePage,
  preferences: PreferencesPage,
  'connected-apps': ConnectedAppsPage,
};

export function LegacySettings({ section }: { section: LegacySettingsSection }) {
  const { ws, scope, token } = useShell();
  const qc = useQueryClient();
  const key = [...qk.settings(scope, 'legacy-context')];
  const q = useQuery({
    queryKey: key,
    queryFn: async () => {
      const [workspace, me] = await Promise.all([workspaceApi.getWorkspace(), workspaceApi.getMe()]);
      return { workspace, me };
    },
    staleTime: 30_000,
  });
  const refreshWorkspace = useCallback(async () => { await qc.invalidateQueries({ queryKey: key }); }, [qc]); // eslint-disable-line react-hooks/exhaustive-deps
  const value = useMemo<AdminSettingsValue | null>(() => (q.data
    ? { workspaceId: ws, workspace: q.data.workspace, me: q.data.me, token: token || '', refreshWorkspace, query: '' }
    : null), [q.data, ws, token, refreshWorkspace]);
  const Page = PAGES[section];
  if (q.isError) return <div className="oaui-empty">{ot('col2.loadFailed')}</div>;
  if (!value) return <div className="oaui-skeleton" />;
  if (!Page) return <div className="oaui-empty">{ot('screen.notFound')}</div>;
  if (!canAccessSettingsSection(value.me, section)) {
    return <p className="oaui-notice" data-legacy-denied>{ot('settings.adminOnly')}</p>;
  }
  return (
    <AdminSettingsContext.Provider value={value}>
      <I18nOverlay messages={LEGACY_JA_ALL} localeTag="ja-JP">
        <div className="oaui-legacy-host" data-legacy-settings={section}>
          <Page />
        </div>
      </I18nOverlay>
    </AdminSettingsContext.Provider>
  );
}
