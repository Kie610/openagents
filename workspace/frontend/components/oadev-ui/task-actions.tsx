'use client';

/**
 * The task's operations, exactly as the read API listed them (spec §5, §6):
 * one main button, the rest folded, the blocked ones with their reason. Every
 * place that acts on a task (detail, board panel) uses this, so they cannot
 * disagree. Nothing is updated optimistically: after a call the project's
 * queries are refetched (and oadev.changed does the same for everyone else).
 */
import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog';
import { ApiError } from '@/lib/api';
import { runAction, type TaskAction, type TaskDetail } from '@/lib/oadev-ui/client';
import { ot } from '@/lib/oadev-ui/i18n';
import { qk } from '@/lib/oadev-ui/keys';
import { dialogFor, label, splitActions } from '@/lib/oadev-ui/tasks';
import { useShell } from './shell-context';

const FORM_ONLY = new Set(['reassign', 'decompose']);

export function errorText(e: unknown): string {
  if (e instanceof ApiError) return e.serverMessage || `${e.status}`;
  return e instanceof Error ? e.message : String(e);
}

/** One operation, confirmed in a dialog. preset: open a judgement already set to accept / return (inbox keys). */
export function ActionDialog({ action, onClose, onDone, preset }: { action: TaskAction; onClose: () => void; onDone: () => void; preset?: 'accepted' | 'returned' }) {
  const kind = dialogFor(action.name);
  const [result, setResult] = useState<'accepted' | 'returned'>(preset ?? 'accepted');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const needsReason = kind === 'reason' || (kind === 'judge' && result === 'returned');
  const submit = async () => {
    if (needsReason && !note.trim()) return;
    setBusy(true);
    try {
      const body: Record<string, unknown> =
        kind === 'judge' ? { result: action.name === 'final_check' ? (result === 'accepted' ? 'approved' : 'rejected') : result, note: note.trim() || undefined }
        : kind === 'reason' ? { reason: note.trim(), note: note.trim() }
        : note.trim() ? { note: note.trim() } : {};
      await runAction(action, body);
      toast.success(ot('dialog.done'));
      onDone();
    } catch (e) {
      toast.error(ot('dialog.failed', { why: errorText(e) }));
      onDone();   // re-read: the state may have moved on
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className="oaui oaui-dialog">
        <DialogTitle>{label('action', action.name)}</DialogTitle>
        {kind === 'judge' && (
          <div className="oaui-choice" role="radiogroup">
            <label><input type="radio" checked={result === 'accepted'} onChange={() => setResult('accepted')} /> {ot('dialog.accept')}</label>
            <label><input type="radio" checked={result === 'returned'} onChange={() => setResult('returned')} /> {ot('dialog.return')}</label>
          </div>
        )}
        <textarea className="oaui-input" rows={3} value={note} onChange={(e) => setNote(e.target.value)}
          placeholder={needsReason ? ot('dialog.reasonRequired') : ot('dialog.note')} aria-label={ot('dialog.note')} />
        <div className="oaui-dialog-foot">
          <button className="oaui-link" onClick={onClose}>{ot('dialog.cancel')}</button>
          <button className="oaui-btn" disabled={busy || (needsReason && !note.trim())} onClick={submit}>{ot('dialog.ok')}</button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

export function TaskActions({ pid, detail }: { pid: string; detail: TaskDetail }) {
  const { scope } = useShell();
  const qc = useQueryClient();
  const [open, setOpen] = useState<TaskAction | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  // editing operations with their own forms (reassign, decompose) come with U3; the flow does not need them
  const { primary, rest } = splitActions(detail.actions.filter((a) => !FORM_ONLY.has(a.name)));
  const refresh = () => Promise.all([
    qc.invalidateQueries({ queryKey: qk.project(scope, pid) }),
    qc.invalidateQueries({ queryKey: [...qk.all(scope), 'inbox'] }),
  ]);

  const run = async (a: TaskAction) => {
    if (dialogFor(a.name) !== 'none' || a.needs.some((n) => !n.endsWith('?'))) { setOpen(a); return; }
    setBusy(a.name);
    try {
      await runAction(a);
      toast.success(ot('dialog.done'));
    } catch (e) {
      toast.error(ot('dialog.failed', { why: errorText(e) }));
    } finally {
      setBusy(null);
      void refresh();
    }
  };

  return (
    <div className="oaui-actions">
      {primary && (
        <button className="oaui-btn oaui-primary" data-action={primary.name} disabled={busy !== null} onClick={() => run(primary)}>
          {label('action', primary.name)}
        </button>
      )}
      {rest.length > 0 && (
        <details className="oaui-more">
          <summary>{ot('detail.more')}</summary>
          {rest.map((a) => (
            <button key={a.name} className="oaui-btn ghost" data-action={a.name} disabled={busy !== null} onClick={() => run(a)}>
              {label('action', a.name)}
            </button>
          ))}
        </details>
      )}
      {detail.blocked.length > 0 && (
        <div className="oaui-blocked">
          <h4 className="oaui-cat">{ot('detail.cannot')}</h4>
          <ul>
            {detail.blocked.map((b) => (
              <li key={b.name} data-blocked={b.name} data-reason={b.reason_code}>
                <span>{label('action', b.name)}</span><span className="oaui-muted">{label('reason', b.reason_code)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {open && <ActionDialog action={open} onClose={() => setOpen(null)} onDone={() => { setOpen(null); void refresh(); }} />}
    </div>
  );
}
