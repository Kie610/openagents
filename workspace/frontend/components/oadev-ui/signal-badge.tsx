'use client';

/**
 * N1 (Kie 2026-11-30): the one badge. Red with a count = something needs you; a blue dot (no number) = a notice;
 * red wins. Fed only by the server's `counts.signals` (lib/oadev-ui/n1).
 */
import { ot } from '@/lib/oadev-ui/i18n';
import { badgeOf, type SignalCell } from '@/lib/oadev-ui/n1';

export function SignalBadge({ cell, name, inline = false }: { cell?: SignalCell | null; name: string; inline?: boolean }) {
  const b = badgeOf(cell);
  if (!b) return null;
  const cls = `oaui-badge${inline ? ' inline' : ''}`;
  if (b.tone === 'red') {
    return <span className={cls} data-badge={name} data-tone="red" title={ot('signal.red', { n: b.n })}>{b.n > 99 ? '99+' : b.n}</span>;
  }
  return <span className={`${cls} blue`} data-badge={name} data-tone="blue" role="img" aria-label={ot('signal.blue')} title={ot('signal.blue')} />;
}
