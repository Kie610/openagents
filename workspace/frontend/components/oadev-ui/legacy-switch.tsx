'use client';

/**
 * OAdev fork — the legacy UI is off (stage 2, Kie 2026-11-28). A legacy workspace page goes to the
 * same place under /w at once: no saved choice, no `?legacy=1`, no switch in the user menu.
 */
import { useEffect } from 'react';
import { newPathForLegacy } from '@/lib/oadev-ui/routes';

export function useOadevShellRedirect(ready: boolean) {
  useEffect(() => {
    if (!ready) return;
    const to = newPathForLegacy(window.location.pathname);
    if (to) window.location.replace(to);
  }, [ready]);
}
