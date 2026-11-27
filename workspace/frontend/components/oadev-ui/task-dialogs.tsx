'use client';

/**
 * Decompose (spec U3-U4 §4) and reassign (§5), carried over from U1. Opened by
 * the URL (?new=decompose / ?new=reassign) from the actions the task read
 * lists — a person without those actions never sees them. The server decides;
 * nothing is updated optimistically.
 */
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog';
import { decompose, reassign, type DecomposeItem } from '@/lib/oadev-ui/client';
import { ot, type OtKey } from '@/lib/oadev-ui/i18n';
import { qk } from '@/lib/oadev-ui/keys';
import { useShell } from './shell-context';
import { usePlan, useProjectDetail, useTask } from './queries';
import { errorText } from './task-actions';

function useCloseNew() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  return () => {
    const p = new URLSearchParams(params);
    p.delete('new');
    const qs = p.toString();
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
  };
}

const KEYS = 'abcdefghijklmnopqrstuvwxyz';

export function DecomposeDialog({ pid, tid }: { pid: string; tid: string }) {
  const { scope } = useShell();
  const qc = useQueryClient();
  const close = useCloseNew();
  const members = useProjectDetail(pid).data?.members ?? [];
  const plan = usePlan(pid, tid);
  const task = useTask(pid, tid);
  const [items, setItems] = useState<DecomposeItem[]>([{ key: 'a', title: '', member_id: '' }]);
  const [confirmation, setConfirmation] = useState('');
  const [finalCheck, setFinalCheck] = useState('');
  const [supersede, setSupersede] = useState(false);
  const [busy, setBusy] = useState(false);
  const hasPlan = !!plan.data?.current;
  const allowed = task.data?.actions.some((a) => a.name === 'decompose') || hasPlan;
  const ready = items.length > 0 && items.every((i) => i.title.trim() && i.member_id) && (!hasPlan || supersede);
  const set = (n: number, patch: Partial<DecomposeItem>) => setItems((xs) => xs.map((x, i) => (i === n ? { ...x, ...patch } : x)));

  const submit = async () => {
    if (!ready || busy) return;
    setBusy(true);
    try {
      await decompose(pid, tid, {
        items: items.map((i) => ({ ...i, title: i.title.trim(), requirement: i.requirement?.trim() || undefined })),
        ...(confirmation ? { confirmation } : {}), ...(finalCheck ? { final_check: finalCheck } : {}),
        ...(hasPlan ? { supersede: true } : {}),
      });
      toast.success(ot('dialog.done'));
      void qc.invalidateQueries({ queryKey: qk.project(scope, pid) });
      void qc.invalidateQueries({ queryKey: [...qk.all(scope), 'inbox'] });
      close();
    } catch (e) {
      toast.error(ot('dialog.failed', { why: errorText(e) }));
    } finally {
      setBusy(false);
    }
  };

  if (task.isSuccess && !allowed) return null;
  return (
    <Dialog open onOpenChange={(o) => { if (!o) close(); }}>
      <DialogContent className="oaui oaui-dialog oaui-dialog-wide" data-dialog="decompose">
        <DialogTitle>{ot('decompose.title')}</DialogTitle>
        <table className="oaui-table">
          <thead><tr><th>{ot('decompose.key')}</th><th>{ot('task.title')}</th><th>{ot('task.assignee')}</th><th>{ot('decompose.requirement')}</th><th /></tr></thead>
          <tbody>
            {items.map((it, n) => (
              <tr key={n} data-item-row={n}>
                <td className="oaui-mono">{it.key}</td>
                <td><input className="oaui-input" value={it.title} name={`title-${n}`} onChange={(e) => set(n, { title: e.target.value })} /></td>
                <td>
                  <select className="oaui-select" value={it.member_id} name={`member-${n}`} onChange={(e) => set(n, { member_id: e.target.value })}>
                    <option value="">—</option>
                    {members.map((m) => <option key={m.id} value={m.id}>{m.display_name || m.ref}</option>)}
                  </select>
                </td>
                <td><input className="oaui-input" value={it.requirement ?? ''} onChange={(e) => set(n, { requirement: e.target.value })} /></td>
                <td>{items.length > 1 && <button className="oaui-link" onClick={() => setItems((xs) => xs.filter((_, i) => i !== n))}>×</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <button className="oaui-link" data-add-item disabled={items.length >= KEYS.length}
          onClick={() => setItems((xs) => [...xs, { key: KEYS[xs.length], title: '', member_id: '' }])}>{ot('decompose.add')}</button>
        <div className="oaui-field-row">
          <label className="oaui-field">{ot('decompose.confirmation')}
            <select className="oaui-select" value={confirmation} onChange={(e) => setConfirmation(e.target.value)} name="confirmation">
              <option value="">{ot('decompose.confirmDefault')}</option>
              <option value="person">{ot('decompose.confirmPerson')}</option>
            </select>
          </label>
          <label className="oaui-field">{ot('decompose.finalCheck')}
            <select className="oaui-select" value={finalCheck} onChange={(e) => setFinalCheck(e.target.value)} name="final_check">
              <option value="">{ot('decompose.confirmDefault')}</option>
              {(['person', 'agent', 'none'] as const).map((v) => <option key={v} value={v}>{ot(`final.${v}` as OtKey)}</option>)}
            </select>
          </label>
        </div>
        {hasPlan && <label className="oaui-check"><input type="checkbox" checked={supersede} onChange={(e) => setSupersede(e.target.checked)} />{ot('decompose.supersede')}</label>}
        <div className="oaui-dialog-foot">
          <button className="oaui-link" onClick={close}>{ot('dialog.cancel')}</button>
          <button className="oaui-btn" disabled={!ready || busy} onClick={submit} data-submit>{ot('decompose.submit')}</button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

export function ReassignDialog({ pid, tid }: { pid: string; tid: string }) {
  const { scope } = useShell();
  const qc = useQueryClient();
  const close = useCloseNew();
  const task = useTask(pid, tid);
  const members = useProjectDetail(pid).data?.members ?? [];
  const current = task.data?.task.assignee?.member_id;
  const [member, setMember] = useState('');
  const [busy, setBusy] = useState(false);
  if (task.isSuccess && !task.data.actions.some((a) => a.name === 'reassign')) return null;
  const submit = async () => {
    if (!member || busy) return;
    setBusy(true);
    try {
      await reassign(pid, tid, member);
      toast.success(ot('dialog.done'));
      void qc.invalidateQueries({ queryKey: qk.project(scope, pid) });
      void qc.invalidateQueries({ queryKey: [...qk.all(scope), 'inbox'] });
      close();
    } catch (e) {
      toast.error(ot('dialog.failed', { why: errorText(e) }));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open onOpenChange={(o) => { if (!o) close(); }}>
      <DialogContent className="oaui oaui-dialog" data-dialog="reassign">
        <DialogTitle>{ot('reassign.title')}</DialogTitle>
        <label className="oaui-field">{ot('task.assignee')}
          <select className="oaui-select" value={member} onChange={(e) => setMember(e.target.value)} name="member">
            <option value="">—</option>
            {members.filter((m) => m.id !== current).map((m) => <option key={m.id} value={m.id}>{m.display_name || m.ref}</option>)}
          </select>
        </label>
        <p className="oaui-muted">{ot('reassign.hint')}</p>
        <div className="oaui-dialog-foot">
          <button className="oaui-link" onClick={close}>{ot('dialog.cancel')}</button>
          <button className="oaui-btn" disabled={!member || busy} onClick={submit} data-submit>{ot('reassign.submit')}</button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
