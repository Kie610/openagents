'use client';

/**
 * Query cache + the one realtime connection of the new shell.
 *
 * TanStack Query lives only here (not in the legacy UI). The stream feeds the
 * caches: new messages are merged into their channel; `oadev.changed` and
 * upstream approval decisions invalidate the project they touch. Nothing is
 * updated optimistically — writes wait for the server.
 */
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { configureClient, refreshBearer, setClientBearer, streamUrl } from '@/lib/oadev-ui/client';
import { qk, type Scope } from '@/lib/oadev-ui/keys';
import { type Conversation } from '@/lib/oadev-ui/messages';
import { addLive } from '@/lib/oadev-ui/u24';
import { RealtimeConnection, routeEvent, type ConnStatus } from '@/lib/oadev-ui/realtime';
import { ShellContext, type ShellValue } from './shell-context';

export function ShellProviders({ ws, token, idToken, me, children }: {
  ws: string; token: string; idToken: string; me: { email: string; name: string }; children: ReactNode;
}) {
  // configure synchronously so the first queries already carry credentials
  const configured = useRef<string | null>(null);
  if (configured.current !== `${ws}\n${token}`) {
    configureClient(ws, token, idToken);
    configured.current = `${ws}\n${token}`;
  }
  const tokenRef = useRef(idToken);
  tokenRef.current = idToken;

  const scope: Scope = useMemo(() => ({ ws, who: me.email || 'token' }), [ws, me.email]);
  const [qc] = useState(() => new QueryClient({
    defaultOptions: { queries: { staleTime: 30_000, retry: 1, refetchOnWindowFocus: false }, mutations: { retry: 0 } },
  }));
  const [conn, setConn] = useState<{ status: ConnStatus; retryInMs: number | null }>({ status: 'connecting', retryInMs: null });
  const rt = useRef<RealtimeConnection | null>(null);

  useEffect(() => {
    const c = new RealtimeConnection({
      url: streamUrl,
      token: () => tokenRef.current,
      refresh: refreshBearer,
      onStatus: (status, retryInMs) => setConn({ status, retryInMs }),
      onEvent: (raw) => {
        const r = routeEvent(raw as never);
        if (!r) return;
        if (r.type === 'message') {
          qc.setQueryData<Conversation>(qk.messages(scope, r.channel), (old) =>
            old ? addLive(old, [r.event]) : old);   // U24: counted, not added, while the reader is back in history
          // a post that mentions this person adds a row to their inbox
          const p = (r.event.payload || {}) as { mentioned_humans?: string[] };
          if (me.email && (p.mentioned_humans || []).includes(me.email)) void qc.invalidateQueries({ queryKey: [...qk.all(scope), 'inbox'] });
        } else if (r.type === 'inbox') {
          void qc.invalidateQueries({ queryKey: [...qk.all(scope), 'inbox'] });
        } else if (r.type === 'changed') {
          void qc.invalidateQueries({ queryKey: [...qk.all(scope), 'inbox'] });   // any change can add or settle a row
          if (r.projectId) void qc.invalidateQueries({ queryKey: qk.project(scope, r.projectId) });
          if (r.projectId) void qc.invalidateQueries({ queryKey: qk.overview(scope) });   // its rows are every project's metrics
          else void qc.invalidateQueries({ queryKey: [...qk.all(scope), 'project'] });
          if (r.kind === 'project') void qc.invalidateQueries({ queryKey: qk.projects(scope) });
          if (r.kind === 'approval' || r.kind === 'task' || r.kind === 'decomposition') {
            void qc.invalidateQueries({ queryKey: [...qk.all(scope), 'approval'] });
          }
        } else if (r.type === 'channels') {
          void qc.invalidateQueries({ queryKey: [...qk.all(scope), 'inbox'] });
          void qc.invalidateQueries({ queryKey: qk.discover(scope) });
          void qc.invalidateQueries({ queryKey: [...qk.all(scope), 'project'] });
        }
      },
    });
    rt.current = c;
    c.start();
    return () => { c.stop(); rt.current = null; };
  }, [qc, scope, me.email]);

  // a refreshed identity token: requests use it at once, the stream reconnects with it
  const lastToken = useRef(idToken);
  useEffect(() => {
    if (lastToken.current === idToken) return;
    lastToken.current = idToken;
    setClientBearer(idToken);
    rt.current?.restart();
  }, [idToken]);

  const value: ShellValue = useMemo(() => ({ ws, scope, me, conn, token }), [ws, scope, me, conn, token]);
  return (
    <QueryClientProvider client={qc}>
      <ShellContext.Provider value={value}>{children}</ShellContext.Provider>
    </QueryClientProvider>
  );
}
