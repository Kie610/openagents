'use client';

/**
 * OAdev fork — the switch between the legacy UI and the new one, used from the
 * legacy side (U0b). The choice is the personal setting `oadev_ui`, so it
 * follows the person to every device and needs no rebuild:
 *
 *  - useOadevShellRedirect: a legacy page goes to the same place under /w unless
 *    the person saved "legacy" — the new UI is the default since 2026-11-27
 *    (Kie, stage 1). `?legacy=1` opens the legacy page once; when the setting
 *    cannot be read, nobody is moved (the way back is never blocked)
 *  - OadevShellMenuItem: the user-menu entry that makes the switch
 */
import { useEffect, useState } from 'react';
import { ArrowRightLeft } from 'lucide-react';
import { DropdownMenuItem } from '@/components/ui/dropdown-menu';
import { effectiveShell, getShellChoice, putShellChoice } from '@/lib/oadev-ui/client';
import { ot } from '@/lib/oadev-ui/i18n';
import { newPathForLegacy } from '@/lib/oadev-ui/routes';

function target(): string | null {
  return newPathForLegacy(window.location.pathname);
}

export function useOadevShellRedirect(ready: boolean) {
  useEffect(() => {
    if (!ready) return;
    if (new URLSearchParams(window.location.search).get('legacy') === '1') return;
    let cancelled = false;
    getShellChoice()
      .then((choice) => {
        const to = target();
        if (!cancelled && effectiveShell(choice) === 'new' && to) window.location.replace(to);
      })
      .catch(() => { /* the setting could not be read: stay where the person is */ });
    return () => { cancelled = true; };
  }, [ready]);
}

export function OadevShellMenuItem() {
  const [busy, setBusy] = useState(false);
  return (
    <DropdownMenuItem
      disabled={busy}
      onSelect={(e) => {
        e.preventDefault();
        setBusy(true);
        void putShellChoice('new')
          .catch(() => { /* open it anyway */ })
          .finally(() => { const to = target(); if (to) window.location.assign(to); });
      }}
    >
      <ArrowRightLeft />
      {busy ? ot('legacy.switching') : ot('legacy.switchToNew')}
    </DropdownMenuItem>
  );
}
