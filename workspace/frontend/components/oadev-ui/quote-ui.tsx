'use client';

/**
 * U15-2 (Kie 2026-11-29): a quoted post as a card, like Teams — the sender and time on top, the text (its own lines
 * kept) below. In the composer it has × to take it out; in a post, pressing it goes to the original.
 */
import { Quote, X } from 'lucide-react';
import { formatStamp } from '@/lib/oadev-ui/format';
import { ot } from '@/lib/oadev-ui/i18n';
import type { QuoteRef } from '@/lib/oadev-ui/u15';

export function QuoteCard({ quote, onJump, onRemove }: { quote: QuoteRef; onJump?: () => void; onRemove?: () => void }) {
  const head = (
    <span className="oaui-quote-head"><Quote size={12} aria-hidden /><b>{quote.sender}</b>{quote.ts ? <time className="oaui-mono">{formatStamp(quote.ts)}</time> : null}</span>
  );
  const body = <span className="oaui-quote-text">{quote.excerpt}</span>;
  return (
    <div className="oaui-quote" data-quote={quote.message_id}>
      {onJump ? (
        <button type="button" className="oaui-quote-main" onClick={onJump} title={ot('reply.jump')} data-quote-jump>{head}{body}</button>
      ) : <div className="oaui-quote-main">{head}{body}</div>}
      {onRemove && <button type="button" className="oaui-icon oaui-quote-x" onClick={onRemove} aria-label={ot('reply.cancel')} title={ot('reply.cancel')} data-quote-remove><X size={14} /></button>}
    </div>
  );
}
