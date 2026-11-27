'use client';

/**
 * The new shell's entrance: the signed-in person and the workspace token,
 * resolved the same way the legacy page does (URL ?token=, else the account's
 * workspace list), without mounting the legacy WorkspaceProvider.
 */
import { useEffect, useState, type ReactNode } from 'react';
import { useSearchParams } from 'next/navigation';
import { useOpenAgentsAuth } from '@/lib/openagents-auth-context';
import { redirectToLogin } from '@/lib/auth-redirects';
import { recallWorkspaceToken, rememberWorkspaceToken } from '@/lib/workspace-snapshot';
import { getApiBaseUrl } from '@/lib/api-base';
import { ot } from '@/lib/oadev-ui/i18n';

type Gate =
  | { kind: 'loading' }
  | { kind: 'ok'; token: string }
  | { kind: 'not_found' }
  | { kind: 'no_access' }
  | { kind: 'error' };

export interface GateResult {
  token: string;
  idToken: string;
  me: { email: string; name: string };
}

function Screen({ children }: { children: ReactNode }) {
  return <div className="oaui-gate">{children}</div>;
}

export function ShellGate({ ws, children }: { ws: string; children: (r: GateResult) => ReactNode }) {
  const params = useSearchParams();
  const urlToken = params.get('token');
  const { user, idToken, loading, isOpenAgentsDomain } = useOpenAgentsAuth();
  const [gate, setGate] = useState<Gate>(() => {
    if (urlToken) return { kind: 'ok', token: urlToken };
    const known = idToken ? recallWorkspaceToken(ws, idToken) : null;
    return known !== null ? { kind: 'ok', token: known } : { kind: 'loading' };
  });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!loading && isOpenAgentsDomain && (!user || !idToken)) redirectToLogin();
  }, [loading, isOpenAgentsDomain, user, idToken]);

  useEffect(() => {
    if (urlToken) { setGate({ kind: 'ok', token: urlToken }); return; }
    if (!idToken) return;
    let cancelled = false;
    const known = recallWorkspaceToken(ws, idToken);
    (async () => {
      try {
        const { listAccountWorkspaces } = await import('@/lib/account-api');
        const all = await listAccountWorkspaces(idToken, AbortSignal.timeout(15_000));
        if (cancelled) return;
        const match = all.find((w) => w.slug === ws || w.workspaceId === ws);
        if (match) {
          rememberWorkspaceToken(ws, idToken, match.token || '');
          setGate((prev) => (prev.kind === 'ok' && prev.token === (match.token || '') ? prev : { kind: 'ok', token: match.token || '' }));
          return;
        }
        const res = await fetch(`${getApiBaseUrl()}/v1/workspaces/${encodeURIComponent(ws)}`, { cache: 'no-store', signal: AbortSignal.timeout(8_000) });
        if (!cancelled) setGate(res.status === 404 ? { kind: 'not_found' } : { kind: 'no_access' });
      } catch {
        if (!cancelled && known === null) setGate({ kind: 'error' });
      }
    })();
    return () => { cancelled = true; };
  }, [ws, idToken, urlToken, attempt]);

  if (loading || (isOpenAgentsDomain && (!user || !idToken))) return <Screen>{ot('gate.loading')}</Screen>;
  if (!isOpenAgentsDomain && !urlToken) return <Screen>{ot('gate.missingToken')}</Screen>;
  if (gate.kind === 'loading') return <Screen>{ot('gate.loading')}</Screen>;
  if (gate.kind !== 'ok') {
    const text = gate.kind === 'not_found' ? ot('gate.notFound') : gate.kind === 'no_access' ? ot('gate.noAccess') : ot('gate.failed');
    return (
      <Screen>
        <p>{text}</p>
        {gate.kind === 'error' && <button className="oaui-btn" onClick={() => setAttempt((a) => a + 1)}>{ot('gate.retry')}</button>}
      </Screen>
    );
  }
  return <>{children({
    token: gate.token,
    idToken: idToken || '',
    me: { email: user?.email || '', name: user?.displayName || user?.email || '' },
  })}</>;
}
