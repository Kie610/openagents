'use client';

/**
 * U15-3 (Kie 2026-11-29): the thread manners.
 *  - made from the post's menu (or its thread button), with a title (prefilled from the post);
 *  - the thread starts with the post it was made from (shown at its top), and its first message names that post's
 *    author (prefilled in the composer);
 *  - the post shows that a thread was made from it, and the parent channel gets a notice 「…がスレッドを作成しました」
 *    (posted by the server, it wakes nobody) with a link to the thread.
 */
import Link from 'next/link';
import { useState } from 'react';
import { MessageSquareText } from 'lucide-react';
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog';
import { ot } from '@/lib/oadev-ui/i18n';
import type { ONMEvent } from '@/lib/types';
import { titleFrom } from '@/lib/oadev-ui/u15';

export { authorHandle } from '@/lib/oadev-ui/u15';

export function ThreadDialog({ root, onCreate, onClose }: { root: ONMEvent; onCreate: (title: string) => Promise<void>; onClose: () => void }) {
  const [title, setTitle] = useState(() => titleFrom((((root.payload || {}) as Record<string, unknown>).content as string) || ''));
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (busy) return;
    setBusy(true);
    try { await onCreate(title.trim()); } finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className="oaui-dialog" data-dialog="thread">
        <DialogTitle>{ot('thread.dialogTitle')}</DialogTitle>
        <label className="oaui-field">{ot('thread.titleLabel')}
          <input className="oaui-input" value={title} maxLength={100} onChange={(e) => setTitle(e.target.value)} autoFocus name="thread-title"
            autoComplete="off" data-thread-title onKeyDown={(e) => { if (e.key === 'Enter' && !e.nativeEvent.isComposing) void submit(); }} />
        </label>
        <p className="oaui-muted">{ot('thread.dialogHint')}</p>
        <div className="oaui-dialog-foot">
          <button className="oaui-link" onClick={onClose}>{ot('dialog.cancel')}</button>
          <button className="oaui-btn" disabled={busy} onClick={submit} data-thread-create>{ot('thread.create')}</button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** Under a post a thread was made from: the way into it. */
export function ThreadChip({ href, title }: { href: string; title: string | null }) {
  return (
    <Link href={href} className="oaui-thread-chip" data-thread-chip>
      <MessageSquareText size={12} aria-hidden /><span className="oaui-ellipsis">{ot('thread.chip', { title: title || ot('thread.untitled') })}</span>
    </Link>
  );
}
