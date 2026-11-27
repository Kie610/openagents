'use client';

/** "旧 UI で開く": switches the personal setting back to the legacy UI and opens the same place there. */
import { useState } from 'react';
import { putShellChoice } from '@/lib/oadev-ui/client';
import { ot } from '@/lib/oadev-ui/i18n';
import { paths } from '@/lib/oadev-ui/routes';

export function LegacyLink({ ws, channel }: { ws: string; channel?: string }) {
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    try { await putShellChoice('legacy'); } catch { /* open it anyway; the setting stays as it was */ }
    window.location.assign(paths.legacy(ws, channel).replace('?legacy=1', ''));
  };
  return (
    <button className="oaui-link" onClick={go} disabled={busy}>
      {busy ? ot('legacy.switching') : ot('legacy.open')}
    </button>
  );
}
