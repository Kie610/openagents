'use client';

/**
 * The task's operations, exactly as the read API listed them (spec §5, §6):
 * one main button, the rest folded, the blocked ones with their reason. Every
 * place that acts on a task (detail, board panel) uses this, so they cannot
 * disagree. Nothing is updated optimistically: after a call the project's
 * queries are refetched (and oadev.changed does the same for everyone else).
 */
import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog';
import { ApiError } from '@/lib/api';
import { runAction, type TaskAction, type TaskDetail } from '@/lib/oadev-ui/client';
import { ot, type OtKey } from '@/lib/oadev-ui/i18n';
import { waitingKey } from '@/lib/oadev-ui/u23';
import { qk } from '@/lib/oadev-ui/keys';
import { dialogFor, label, splitActions } from '@/lib/oadev-ui/tasks';
import { useShell } from './shell-context';

/** Operations with their own form (U3-U4 §4-5): they open a dialog through the URL. */
const FORM_DIALOG: Record<string, string> = { reassign: 'reassign', decompose: 'decompose' };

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
  const needsReason = kind === 'reason' || kind === 'report' || (kind === 'judge' && result === 'returned');
  const submit = async () => {
    if (needsReason && !note.trim()) return;
    setBusy(true);
    try {
      const body: Record<string, unknown> =
        kind === 'judge' ? { result: action.name === 'final_check' ? (result === 'accepted' ? 'approved' : 'rejected') : result, note: note.trim() || undefined }
        : kind === 'reason' || kind === 'report' ? { reason: note.trim(), note: note.trim() }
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
        <DialogTitle>{kind === 'report' ? ot('report.title') : label('action', action.name)}</DialogTitle>
        {kind === 'judge' && (
          <div className="oaui-choice" role="radiogroup">
            <label><input type="radio" checked={result === 'accepted'} onChange={() => setResult('accepted')} /> {ot('dialog.accept')}</label>
            <label><input type="radio" checked={result === 'returned'} onChange={() => setResult('returned')} /> {ot('dialog.return')}</label>
          </div>
        )}
        <textarea className="oaui-input" rows={kind === 'report' ? 6 : 3} value={note} onChange={(e) => setNote(e.target.value)} data-dialog-text={kind}
          placeholder={kind === 'report' ? ot('report.placeholder') : needsReason ? ot('dialog.reasonRequired') : ot('dialog.note')} aria-label={ot('dialog.note')} />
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
  const router = useRouter();
  const { primary, rest: others } = splitActions(detail.actions);
  const waiting = waitingKey(detail.next);   // U23: whose turn it is, for the greyed steps
  // U9 B-6: 「分解する」 is promoted next to the main button instead of hiding under 「その他」
  // U23: next to 「受諾する」 its pair 「辞退する」, and an owner's 「自分が引き受ける」, are in sight too
  // Kie 2026-12-01: an approval shows its rejection in sight as well (approve and return are both explicit)
  const lift = new Set(['decompose', 'take', ...(primary?.name === 'accept' ? ['decline'] : []),
    ...(primary?.name === 'approve_gate' ? ['reject_gate'] : [])]);
  const promotedAll = others.filter((a) => lift.has(a.name));
  const rest = others.filter((a) => !lift.has(a.name));
  // U9 B-8: a checked parent closes out with one main button, 「完了にする」 (never automatic)
  const primaryLabel = primary && primary.name === 'complete' && detail.next?.ready ? ot('action.closeOut') : primary ? label('action', primary.name) : '';
  const refresh = () => Promise.all([
    qc.invalidateQueries({ queryKey: qk.project(scope, pid) }),
    qc.invalidateQueries({ queryKey: [...qk.all(scope), 'inbox'] }),
  ]);

  const run = async (a: TaskAction) => {
    if (FORM_DIALOG[a.name]) {
      const p = new URLSearchParams(window.location.search);
      p.set('new', FORM_DIALOG[a.name]);
      if (!window.location.pathname.includes('/tasks/')) p.set('sel', detail.task.id);
      router.replace(`?${p}`, { scroll: false });
      return;
    }
    // U9 B-8: closing out a checked parent is one press; a completion report is written in the dialog (U23)
    const closeOut = a.name === 'complete' && !!detail.next?.ready;
    if (!closeOut && (dialogFor(a.name) !== 'none' || a.needs.some((n) => !n.endsWith('?')))) { setOpen(a); return; }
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
        <button className="oaui-btn oaui-primary" data-action={primary.name} data-ready={detail.next?.ready || undefined} disabled={busy !== null} onClick={() => run(primary)}>
          {primaryLabel}
        </button>
      )}
      {primary && primary.name === 'complete' && detail.next?.ready && <p className="oaui-muted" data-ready-note>{ot('complete.ready')}</p>}
      {promotedAll.map((promoted, i) => (
        <button key={promoted.name} className={`oaui-btn${primary || i > 0 ? ' ghost' : ' oaui-primary'}`} data-action={promoted.name} disabled={busy !== null} onClick={() => run(promoted)}>
          {label('action', promoted.name)}
        </button>
      ))}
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
                <span>{label('action', b.name)}</span>
                <span className="oaui-muted">{b.reason_code === 'not_assignee' && waiting ? ot(`wait.${waiting.action}` as OtKey, { who: waiting.who }) : label('reason', b.reason_code)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {open && <ActionDialog action={open} onClose={() => setOpen(null)} onDone={() => { setOpen(null); void refresh(); }} />}
    </div>
  );
}
