'use client';

import Link from 'next/link';

/**
 * U10: the instrument parts shared by the home (H1) and the metrics (M1) — a vital
 * (label, a big tabular figure with its unit, a day-over-day delta or a guide), the
 * number roll (rolls from the previous value only when it changes; still on first
 * paint and with reduced motion), and the agent state orb (busy / idle / offline).
 */
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { shouldRoll } from '@/lib/oadev-ui/u10';
import { Skel } from './skel';

function reduced(): boolean {
  return typeof window !== 'undefined' && !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
}

export function NumberRoll({ value, format = (n) => n.toLocaleString('ja-JP') }: { value: number; format?: (n: number) => string }) {
  const [shown, setShown] = useState(value);
  const prev = useRef<number | null>(null);
  useEffect(() => {
    const from = prev.current;
    prev.current = value;
    if (!shouldRoll(from, value, reduced())) { setShown(value); return; }
    const start = performance.now();
    let raf = 0;
    const step = (t: number) => {
      const k = Math.min(1, (t - start) / 600);
      const e = 1 - (1 - k) ** 3;
      setShown(Math.round((from as number) + (value - (from as number)) * e));
      if (k < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [value]);
  return <span className="oaui-roll" data-value={value}>{format(shown)}</span>;
}

export function Vital({ id, label, value, unit, note, tone, format, href }: {
  id: string; label: string; value: number | null | undefined; unit?: string; note?: ReactNode;
  tone?: 'warn' | 'bad' | 'good'; format?: (n: number) => string;
  /** N1: a card that counts inbox rows opens those rows */
  href?: string;
}) {
  const body = (
    <div className={`oaui-vital${tone ? ` ${tone}` : ''}${href ? ' link' : ''}`} data-vital={id}>
      <div className="oaui-vital-label">{label}</div>
      <div className="oaui-vital-num">
        {value === null || value === undefined ? <Skel w="3em" h="1.2em" /> : <NumberRoll value={value} format={format} />}
        {unit && <small>{unit}</small>}
      </div>
      {note !== undefined && <div className="oaui-vital-note">{note}</div>}
    </div>
  );
  return href ? <Link href={href} className="oaui-vital-link" data-vital-link={id}>{body}</Link> : body;
}

/** An agent's state as a small orb: busy = the dots move, idle = still, offline = grey, external = a ring (resident outside). */
export function Orb({ state, label }: { state: 'busy' | 'idle' | 'offline' | 'external'; label: string }) {
  return (
    <span className={`oaui-orb ${state}`} title={label} aria-label={label} data-orb={state}>
      <i /><i /><i />
    </span>
  );
}
