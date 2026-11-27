'use client';

/**
 * Decompose (spec U3-U4 §4) and reassign (§5), carried over from U1. Opened by
 * the URL (?new=decompose / ?new=reassign) from the actions the task read
 * lists — a person without those actions never sees them. The server decides;
 * nothing is updated optimistically.
 */
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { useMemo, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog';
import { decompose, listTemplates, reassign, type DecomposeItem } from '@/lib/oadev-ui/client';
import { afterChoices, appendItems, hasCycle } from '@/lib/oadev-ui/u9';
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
    p.delete('add');
    const qs = p.toString();
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
  };
}

const KEYS = 'abcdefghijklmnopqrstuvwxyz';

/**
 * U9 B-6: predecessors per item (cycles are not offered, and the server refuses them too),
 * a template loads additively (hand-written rows stay), and ?add=1 adds items to the current
 * plan — a superseding version that adopts every existing item, which keeps its task and state.
 */
export function DecomposeDialog({ pid, tid }: { pid: string; tid: string }) {
  const { scope } = useShell();
  const qc = useQueryClient();
  const close = useCloseNew();
  const params = useSearchParams();
  const adding = params.get('add') === '1';
  const members = useProjectDetail(pid).data?.members ?? [];
  const plan = usePlan(pid, tid);
  const task = useTask(pid, tid);
  const templates = useQuery({ queryKey: [...qk.all(scope), 'templates', 'decomposition'], queryFn: () => listTemplates('decomposition') });
  const current = plan.data?.current ?? null;
  const locked = useMemo(() => (adding && current ? current.items : []).map((i) => ({
    key: i.key, title: i.title, member_id: members.find((m) => m.ref === i.assignee)?.id ?? '', after: i.after ?? [],
  })), [adding, current, members]);
  const [items, setItems] = useState<DecomposeItem[]>([{ key: 'a', title: '', member_id: '', after: [] }]);
  const [confirmation, setConfirmation] = useState('');
  const [finalCheck, setFinalCheck] = useState('');
  const [supersede, setSupersede] = useState(false);
  const [busy, setBusy] = useState(false);
  const [tpl, setTpl] = useState('');
  const hasPlan = !!current;
  const allowed = task.data?.actions.some((a) => a.name === 'decompose') || hasPlan;
  const usedKeys = new Set(locked.map((i) => i.key));
  const freeKeys = KEYS.split('').filter((k) => !usedKeys.has(k));
  // keys of the editable rows follow the free letters, so adding never collides with the plan's own keys
  const rows = items.map((it, n) => ({ ...it, key: freeKeys[n] ?? it.key }));
  const all = [...locked, ...rows];
  const graph = Object.fromEntries(all.map((i) => [i.key, (i.after ?? []).filter((k) => all.some((x) => x.key === k))]));
  const cyclic = hasCycle(graph);
  const ready = rows.length > 0 && rows.every((i) => i.title.trim() && i.member_id) && !cyclic && (adding || !hasPlan || supersede);
  const set = (n: number, patch: Partial<DecomposeItem>) => setItems((xs) => xs.map((x, i) => (i === n ? { ...x, ...patch } : x)));
  const toggleAfter = (n: number, k: string) => {
    const cur = rows[n].after ?? [];
    set(n, { after: cur.includes(k) ? cur.filter((x) => x !== k) : [...cur, k] });
  };
  const loadTemplate = (id: string) => {
    const t = templates.data?.templates.find((x) => x.id === id);
    const body = (t?.body ?? {}) as { items?: { title?: string; assignee?: unknown; requirement?: string }[] };
    const self = task.data?.task.assignee?.member_id ?? '';
    const incoming = (body.items ?? []).map((i) => {
      const who = i.assignee === 'self' ? self
        : typeof i.assignee === 'object' && i.assignee ? members.find((m) => m.ref === (i.assignee as { member?: string }).member)?.id ?? '' : '';
      return { title: i.title ?? '', member: who, after: [] as string[], requirement: i.requirement };
    });
    const merged = appendItems(items.map((i) => ({ title: i.title, member: i.member_id, after: i.after ?? [] })), incoming);
    setItems(merged.map((m, n) => ({ key: KEYS[n], title: m.title, member_id: m.member, after: m.after,
      requirement: (m as { requirement?: string }).requirement ?? items[n]?.requirement })));
    setTpl('');
  };

  const submit = async () => {
    if (!ready || busy) return;
    setBusy(true);
    try {
      const out = [...locked, ...rows].map((i) => ({ key: i.key, title: i.title.trim(), member_id: i.member_id,
        requirement: (i as DecomposeItem).requirement?.trim() || undefined, after: (i.after ?? []).length ? i.after : undefined }));
      await decompose(pid, tid, {
        items: out,
        ...(confirmation ? { confirmation } : {}), ...(finalCheck ? { final_check: finalCheck } : {}),
        ...(hasPlan ? { supersede: true } : {}),
        ...(adding ? { adopt: locked.map((i) => i.key) } : {}),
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
  const afterCell = (key: string, chosen: string[], onToggle?: (k: string) => void) => {
    const choices = afterChoices(graph, key);
    const others = all.map((x) => x.key).filter((k) => k !== key);
    if (!others.length) return <span className="oaui-muted">{ot('decomp.afterNone')}</span>;
    return (
      <span className="oaui-after" data-after-of={key}>
        {others.map((k) => (
          <label key={k} className="oaui-check oaui-mono" title={choices.includes(k) || chosen.includes(k) ? '' : ot('decomp.cycle')}>
            <input type="checkbox" checked={chosen.includes(k)} disabled={!onToggle || (!chosen.includes(k) && !choices.includes(k))}
              onChange={() => onToggle?.(k)} name={`after-${key}-${k}`} />{k}
          </label>
        ))}
      </span>
    );
  };
  return (
    <Dialog open onOpenChange={(o) => { if (!o) close(); }}>
      <DialogContent className="oaui oaui-dialog oaui-dialog-wide" data-dialog="decompose" data-adding={adding || undefined}>
        <DialogTitle>{adding ? ot('decomp.addItemsTitle') : ot('decompose.title')}</DialogTitle>
        {(templates.data?.templates.length ?? 0) > 0 && (
          <label className="oaui-field" data-template-load>
            <span>{ot('decomp.fromTemplate')}</span>
            <select className="oaui-select" value={tpl} onChange={(e) => loadTemplate(e.target.value)} name="template">
              <option value="">—</option>
              {templates.data?.templates.filter((t) => t.status === 'active').map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </select>
          </label>
        )}
        <table className="oaui-table">
          <thead><tr><th>{ot('decompose.key')}</th><th>{ot('task.title')}</th><th>{ot('task.assignee')}</th><th>{ot('decompose.requirement')}</th><th>{ot('decomp.after')}</th><th /></tr></thead>
          <tbody>
            {locked.map((it) => (
              <tr key={`l-${it.key}`} className="oaui-locked" data-locked-row={it.key}>
                <td className="oaui-mono">{it.key}</td><td>{it.title}</td>
                <td>{members.find((m) => m.id === it.member_id)?.display_name || members.find((m) => m.id === it.member_id)?.ref || ''}</td>
                <td /><td>{afterCell(it.key, it.after)}</td><td />
              </tr>
            ))}
            {rows.map((it, n) => (
              <tr key={n} data-item-row={n}>
                <td className="oaui-mono">{it.key}</td>
                <td><input className="oaui-input" value={it.title} name={`title-${n}`} aria-label={ot('task.title')} onChange={(e) => set(n, { title: e.target.value })} /></td>
                <td>
                  <select className="oaui-select" value={it.member_id} name={`member-${n}`} aria-label={ot('task.assignee')} onChange={(e) => set(n, { member_id: e.target.value })}>
                    <option value="">—</option>
                    {members.map((m) => <option key={m.id} value={m.id}>{m.display_name || m.ref}</option>)}
                  </select>
                </td>
                <td><input className="oaui-input" value={it.requirement ?? ''} aria-label={ot('decompose.requirement')} onChange={(e) => set(n, { requirement: e.target.value })} /></td>
                <td>{afterCell(it.key, it.after ?? [], (k) => toggleAfter(n, k))}</td>
                <td>{items.length > 1 && <button className="oaui-link" onClick={() => setItems((xs) => xs.filter((_, i) => i !== n))} aria-label={ot('decomp.removeItem')}>×</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {cyclic && <p className="oaui-error" role="alert">{ot('decomp.cycle')}</p>}
        <button className="oaui-link" data-add-item disabled={freeKeys.length <= items.length}
          onClick={() => setItems((xs) => [...xs, { key: freeKeys[xs.length] ?? 'z', title: '', member_id: '', after: [] }])}>{ot('decompose.add')}</button>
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
        <p className="oaui-muted">{ot('decomp.finalHelp')}</p>
        {hasPlan && !adding && <label className="oaui-check"><input type="checkbox" checked={supersede} onChange={(e) => setSupersede(e.target.checked)} />{ot('decompose.supersede')}</label>}
        <div className="oaui-dialog-foot">
          <button className="oaui-link" onClick={close}>{ot('dialog.cancel')}</button>
          <button className="oaui-btn" disabled={!ready || busy} onClick={submit} data-submit>{adding ? ot('decomp.addSubmit') : ot('decompose.submit')}</button>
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
