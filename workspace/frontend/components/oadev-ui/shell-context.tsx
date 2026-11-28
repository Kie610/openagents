'use client';

import { createContext, useContext } from 'react';
import type { Scope } from '@/lib/oadev-ui/keys';
import type { ConnStatus } from '@/lib/oadev-ui/realtime';

export interface ShellValue {
  ws: string;
  scope: Scope;
  me: { email: string; name: string };
  /** the workspace (machine) token this shell runs with ('' for an identity-only session) */
  token?: string;
  conn: { status: ConnStatus; retryInMs: number | null };
}

export const ShellContext = createContext<ShellValue | null>(null);

export function useShell(): ShellValue {
  const v = useContext(ShellContext);
  if (!v) throw new Error('useShell must be used inside the new UI shell');
  return v;
}

/** Polling interval while the stream is down; false while it is live. */
export function useFallbackInterval(ms: number): number | false {
  return useShell().conn.status === 'live' ? false : ms;
}
