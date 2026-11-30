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
import { Coalescer, EVENT_MS, TICK_MS } from '@/lib/oadev-ui/refresh';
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
    // speed-up (Kie 2026-11-30): events no longer refresh at once — a burst is merged (lib/oadev-ui/refresh.ts).
    // The inbox, the badges and the overview at most every TICK_MS; what a screen shows within EVENT_MS.
    const later = new Coalescer((key) => { void qc.invalidateQueries({ queryKey: key }); });
    const inbox = () => later.request([...qk.all(scope), 'inbox'], TICK_MS);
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
          if (me.email && (p.mentioned_humans || []).includes(me.email)) inbox();
        } else if (r.type === 'inbox') {
          inbox();
        } else if (r.type === 'changed') {
          inbox();   // any change can add or settle a row
          if (r.projectId) later.request(qk.project(scope, r.projectId), EVENT_MS);
          if (r.projectId) later.request(qk.overview(scope), TICK_MS);   // its rows are every project's metrics
          else later.request([...qk.all(scope), 'project'], EVENT_MS);
          if (r.kind === 'project') later.request(qk.projects(scope), EVENT_MS);
          later.request(qk.channelIndex(scope), EVENT_MS);   // a project's channels or name may have changed
          if (r.kind === 'approval' || r.kind === 'task' || r.kind === 'decomposition') {
            later.request([...qk.all(scope), 'approval'], EVENT_MS);
          }
        } else if (r.type === 'channels') {
          inbox();
          later.request(qk.discover(scope), EVENT_MS);
          later.request(qk.channelIndex(scope), EVENT_MS);
          later.request([...qk.all(scope), 'project'], EVENT_MS);
        }
      },
    });
    rt.current = c;
    c.start();
    return () => { c.stop(); later.stop(); rt.current = null; };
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
