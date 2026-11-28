'use client';

/**
 * U21: the channel's pinned posts — a bar under the channel's heading (「📌 ピン留め N 件」) that opens the list.
 * A row shows who wrote the post, its first line, and who pinned it when; choosing it goes to the post.
 */
import { Pin } from 'lucide-react';
import { formatStamp } from '@/lib/oadev-ui/format';
import { ot } from '@/lib/oadev-ui/i18n';
import type { ONMEvent } from '@/lib/types';
import { pinLine, sortPins, type PinRow } from '@/lib/oadev-ui/u21';

export function PinsBar({ rows, open, onToggle, onOpen, nameOf, whoOf }: {
  rows: PinRow[]; open: boolean; onToggle: () => void; onOpen: (eventId: string) => void;
  /** the post's author as shown in the conversation */
  nameOf: (e: ONMEvent | null | undefined) => string;
  /** a pinner's handle (e-mail) as a name */
  whoOf: (handle: string) => string;
}) {
  const list = sortPins(rows);
  return (
    <div className="oaui-pins" data-pins>
      <button type="button" className="oaui-pins-bar" aria-expanded={open} onClick={onToggle} data-pins-bar>
        <Pin size={13} aria-hidden /><span>{ot('pin.bar', { count: rows.length })}</span>
      </button>
      {open && (
        <ul className="oaui-pins-list" aria-label={ot('pin.title')} data-pins-list>
          {list.map((r) => (
            <li key={r.event_id}>
              <button type="button" className="oaui-pins-row" onClick={() => onOpen(r.event_id)} data-pin-row={r.event_id}>
                <span className="oaui-pins-head">
                  <span className="oaui-pins-author">{nameOf(r.event) || '—'}</span>
                  {r.event?.timestamp ? <time className="oaui-mono oaui-muted">{formatStamp(r.event.timestamp)}</time> : null}
                </span>
                <span className="oaui-pins-text">{r.event ? (pinLine(r.event) || '…') : ot('pin.gone')}</span>
                <span className="oaui-pins-by oaui-muted">{ot('pin.by', { who: whoOf(r.pinned_by), when: formatStamp(Date.parse(r.pinned_at)) })}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
