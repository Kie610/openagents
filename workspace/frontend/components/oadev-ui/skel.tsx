'use client';

/**
 * U9 A-3: the one skeleton of the new UI — a block shaped like the text it stands
 * for, with a shimmer running left to right. Used wherever a name or a number is
 * not known yet (never a raw id, never a "0" that is really "loading").
 */
import { ot } from '@/lib/oadev-ui/i18n';
import { channelName } from '@/lib/oadev-ui/u9';

export function Skel({ w = '6em', h = '1em', block = false }: { w?: string; h?: string; block?: boolean }) {
  return <span className={`oaui-skel${block ? ' block' : ''}`} style={{ width: w, height: h }} aria-busy="true" aria-label={ot('skel.loading')} data-skel />;
}

/** A channel's display name: its title, a non-generated name, a skeleton while loading, else 「名前なし」. */
export function ChannelName({ ch, loading = false, w = '7em' }: { ch: { title?: string | null; name?: string | null } | null | undefined; loading?: boolean; w?: string }) {
  const n = channelName(ch);
  if (n) return <>{n}</>;
  return loading || !ch ? <Skel w={w} /> : <span className="oaui-muted">{ot('chan.untitled')}</span>;
}
