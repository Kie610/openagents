'use client';

/**
 * OAdev new UI (U0b). Its own layout: only the root providers (auth, i18n,
 * theme) are shared with the legacy UI; the legacy WorkspaceProvider is never
 * mounted here.
 */
import { Suspense, use, type ReactNode } from 'react';
import { ShellGate } from '@/components/oadev-ui/shell-gate';
import { ShellProviders } from '@/components/oadev-ui/providers';
import { Shell } from '@/components/oadev-ui/shell';

export default function NewUiLayout({ children, params }: { children: ReactNode; params: Promise<{ ws: string }> }) {
  const { ws } = use(params);
  return (
    <Suspense fallback={null}>
      <ShellGate ws={ws}>
        {(r) => (
          <ShellProviders ws={ws} token={r.token} idToken={r.idToken} me={r.me}>
            <Shell ws={ws}>{children}</Shell>
          </ShellProviders>
        )}
      </ShellGate>
    </Suspense>
  );
}
