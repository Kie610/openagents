'use client';

/**
 * N3 (Kie 2026-11-30, N-b; theme 13): what #通知 carries, set where it shows — on #通知 itself.
 * Defaults: needs-action and close / reopen on; completion reports and approval outcomes off.
 * Only a project owner or a workspace admin may change it (the server checks the same).
 */
import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { NOTIFY_KEYS, patchProject, type NotifySettings as Settings } from '@/lib/oadev-ui/client';
import { errorText } from './task-actions';
import { ot, type OtKey } from '@/lib/oadev-ui/i18n';
import { qk } from '@/lib/oadev-ui/keys';
import { useShell } from './shell-context';
import { useProjectDetail } from './queries';

export function NotifySettings({ projectId }: { projectId: string }) {
  const { scope } = useShell();
  const qc = useQueryClient();
  const detail = useProjectDetail(projectId);
  const [busy, setBusy] = useState(false);
  const cur = detail.data?.notify_settings;
  if (!cur) return null;
  const set = async (key: keyof Settings, on: boolean) => {
    setBusy(true);
    try {
      await patchProject(projectId, { notify_settings: { [key]: on } });
      await qc.invalidateQueries({ queryKey: qk.detail(scope, projectId) });
    } catch (e) {
      toast.error(ot('dialog.failed', { why: errorText(e) }));
    } finally {
      setBusy(false);
    }
  };
  return (
    <details className="oaui-notify-settings" data-notify-settings>
      <summary className="oaui-link oaui-small">{ot('notify.settings')}</summary>
      <p className="oaui-muted oaui-small">{ot('notify.settingsHelp')}</p>
      <ul>
        {NOTIFY_KEYS.map((k) => (
          <li key={k}>
            <label className="oaui-check">
              <input type="checkbox" checked={!!cur[k]} disabled={busy || !detail.data?.can_edit} data-notify-key={k}
                onChange={(e) => void set(k, e.target.checked)} />
              {ot(`notify.key.${k}` as OtKey)}
            </label>
          </li>
        ))}
      </ul>
      {!detail.data?.can_edit && <p className="oaui-muted oaui-small">{ot('notify.ownerOnly')}</p>}
    </details>
  );
}
