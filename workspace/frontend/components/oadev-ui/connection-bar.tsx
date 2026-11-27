'use client';

import { useEffect, useState } from 'react';
import { ot } from '@/lib/oadev-ui/i18n';
import { useShell } from './shell-context';

/** Shown only while the stream is down for more than a moment (plan §6: SSE 切断). */
export function ConnectionBar() {
  const { conn } = useShell();
  const [show, setShow] = useState(false);
  const live = conn.status === 'live';
  // U9 C: only a cut that lasts 3 seconds shows (a reconnect while moving between screens never flashes)
  useEffect(() => {
    if (live) { setShow(false); return; }
    const t = setTimeout(() => setShow(true), 3000);
    return () => clearTimeout(t);
  }, [live]);
  if (!show || conn.status === 'live') return null;
  const seconds = Math.max(1, Math.round((conn.retryInMs ?? 1000) / 1000));
  return <div className="oaui-connbar" role="status">{ot('conn.offline', { seconds })}</div>;
}
