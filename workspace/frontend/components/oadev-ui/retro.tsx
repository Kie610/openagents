'use client';

/**
 * U9 A-1: closing a project, and looking back on it.
 *
 * - CloseProjectButton: 「プロジェクトを閉じる」 / 「再開する」 on the overview. Unfinished tasks only warn.
 *   Closing opens the retrospective right away.
 * - RetroScreen (/w/{ws}/p/{pid}/retro): the automatic summary (period, tasks, phases, cycle time, cost,
 *   deliverables, audit) and an optional memo, a versioned project document tagged "retrospective".
 */
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog';
import { closeProject, createDoc, getRetrospective, reopenProject, updateDoc, type ProjectBrief } from '@/lib/oadev-ui/client';
import { formatLocal } from '@/lib/oadev-ui/format';
import { ot, type OtKey } from '@/lib/oadev-ui/i18n';
import { qk } from '@/lib/oadev-ui/keys';
import { paths } from '@/lib/oadev-ui/routes';
import { label } from '@/lib/oadev-ui/tasks';
import { auditName, compactTokens, formatDuration, formatUsd, principalName } from '@/lib/oadev-ui/u9';
import { useShell } from './shell-context';
import { useProjectDetail } from './queries';
import { errorText } from './task-actions';
import { Skel } from './skel';

export function ClosedBanner({ pid }: { pid: string }) {
  return (
    <div className="oaui-closed-banner" role="status" data-closed-banner>
      <span>{ot('close.banner')}</span>
      <CloseProjectButton pid={pid} name="" status="archived" compact />
    </div>
  );
}

export function CloseProjectButton({ pid, name, status, compact = false }: { pid: string; name: string; status: string; compact?: boolean }) {
  const { ws, scope } = useShell();
  const qc = useQueryClient();
  const router = useRouter();
  const canEdit = !!useProjectDetail(pid).data?.can_edit;
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const openTasks = useQueryClient().getQueryData<{ fixed?: { tasks?: { open?: number } } }>(qk.sidebar(scope, pid))?.fixed?.tasks?.open ?? 0;
  if (!canEdit) return null;
  // the rail and the overview drop a closed project at once (then the re-read confirms it)
  const mark = (st: string) => qc.setQueryData<ProjectBrief[]>(qk.projects(scope), (old) => old?.map((p) => (p.id === pid ? { ...p, status: st } : p)));
  const refresh = () => Promise.all([
    qc.invalidateQueries({ queryKey: qk.projects(scope) }),
    qc.invalidateQueries({ queryKey: qk.project(scope, pid) }),
    qc.invalidateQueries({ queryKey: [...qk.all(scope), 'inbox'] }),
    qc.invalidateQueries({ queryKey: [...qk.all(scope), 'overview'] }),
  ]);
  if (status === 'archived') {
    return (
      <button className={`oaui-btn${compact ? ' ghost' : ''} oaui-head-btn`} data-reopen disabled={busy} onClick={async () => {
        setBusy(true);
        try { await reopenProject(pid); mark('active'); toast.success(ot('close.reopened')); } catch (e) { toast.error(ot('dialog.failed', { why: errorText(e) })); }
        finally { setBusy(false); void refresh(); }
      }}>{ot('close.reopen')}</button>
    );
  }
  const submit = async () => {
    setBusy(true);
    try {
      await closeProject(pid, note.trim() || undefined);
      mark('archived');
      toast.success(ot('close.done'));
      setOpen(false);
      await refresh();
      router.push(paths.section(ws, pid, 'retro'));   // the retrospective opens on closing
    } catch (e) {
      toast.error(ot('dialog.failed', { why: errorText(e) }));
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <button className="oaui-btn ghost oaui-head-btn" data-close-project onClick={() => setOpen(true)}>{ot('close.button')}</button>
      {open && (
        <Dialog open onOpenChange={(o) => { if (!o) setOpen(false); }}>
          <DialogContent className="oaui oaui-dialog" data-dialog="close-project">
            <DialogTitle>{ot('close.confirm', { name })}</DialogTitle>
            <p className="oaui-muted">{ot('close.explain')}</p>
            {openTasks > 0 && <p className="oaui-warn" data-close-warn>{ot('close.warn', { n: openTasks })}</p>}
            <label className="oaui-field">
              <span>{ot('close.note')}</span>
              <textarea className="oaui-input" rows={2} value={note} onChange={(e) => setNote(e.target.value)} name="close-note" />
            </label>
            <div className="oaui-dialog-foot">
              <button className="oaui-link" onClick={() => setOpen(false)}>{ot('dialog.cancel')}</button>
              <button className="oaui-btn" disabled={busy} onClick={submit} data-submit>{ot('close.button')}</button>
            </div>
          </DialogContent>
        </Dialog>
      )}
    </>
  );
}

const TASK_ORDER = ['done', 'in_progress', 'accepted', 'requested', 'declined'];

export function RetroScreen({ pid }: { pid: string }) {
  const { ws, scope } = useShell();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: [...qk.project(scope, pid), 'retro'], queryFn: () => getRetrospective(pid) });
  const r = q.data;
  const [draft, setDraft] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const memo = draft ?? r?.memo?.body ?? '';
  const save = async () => {
    if (!r) return;
    setSaving(true);
    try {
      if (r.memo) await updateDoc(r.memo.doc_id, { expected_version: r.memo.version, body: memo });
      else await createDoc(pid, { kind: 'reference', title: ot('retro.memoTitle', { name: r.project.name }), body: memo, tags: [r.memo_tag] });
      toast.success(ot('retro.saved'));
      setDraft(null);
      void qc.invalidateQueries({ queryKey: [...qk.project(scope, pid), 'retro'] });
    } catch (e) {
      toast.error(ot('dialog.failed', { why: errorText(e) }));
    } finally {
      setSaving(false);
    }
  };
  return (
    <div className="oaui-screen" data-retro>
      <div className="oaui-center-head">
        <span className="oaui-ellipsis">{ot('screen.retro')}</span>
        {r && <CloseProjectButton pid={pid} name={r.project.name} status={r.project.status} />}
      </div>
      {q.isError && <div className="oaui-empty">{ot('screen.notFound')}</div>}
      {!r ? <div className="oaui-retro"><Skel w="60%" h="1.2em" block /><Skel w="40%" block /><Skel w="80%" block /></div> : (
        <div className="oaui-retro">
          <section data-retro-period>
            <h3 className="oaui-cat">{ot('retro.period')}</h3>
            <p>
              {formatLocal(r.period.from)} → {r.period.closed ? formatLocal(r.period.to) : ot('retro.now')}
              <span className="oaui-muted">（{ot('retro.days', { n: r.period.days })}{r.period.closed && r.period.closed_by ? ` ・ ${ot('retro.closedBy', { who: principalName(r.period.closed_by) })}` : ''}）</span>
            </p>
            {r.period.note && <p className="oaui-muted">{r.period.note}</p>}
          </section>
          <section data-retro-tasks>
            <h3 className="oaui-cat">{ot('retro.tasks', { n: r.tasks.total })}</h3>
            <p>{TASK_ORDER.filter((s) => r.tasks.by_status[s]).map((s) => `${label('status', s)} ${r.tasks.by_status[s]}`).join(' ・ ') || '—'}</p>
          </section>
          <section data-retro-phases>
            <h3 className="oaui-cat">{ot('retro.phases')}</h3>
            {r.phases.length === 0 ? <p className="oaui-muted">{ot('retro.none')}</p> : (
              <table className="oaui-table">
                <thead><tr><th>{ot('retro.phase')}</th><th>{ot('retro.assignee')}</th><th>{ot('retro.phaseTasks')}</th><th>{ot('retro.work')}</th></tr></thead>
                <tbody>
                  {r.phases.map((p) => (
                    <tr key={p.phase}>
                      <td>{ot(`phase.${p.phase}` as OtKey) || p.phase}</td>
                      <td>{p.assignee?.display_name || p.assignee?.ref || '—'}</td>
                      <td className="oaui-mono">{p.done}/{p.tasks}</td>
                      <td className="oaui-mono">{formatDuration(p.work_hours)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>
          <section data-retro-cycle>
            <h3 className="oaui-cat">{ot('retro.cycle')}</h3>
            <p className="oaui-mono">{ot('metrics.medianP85', { median: formatDuration(r.cycle.median), p85: formatDuration(r.cycle.p85) })}<span className="oaui-muted">（{ot('retro.points', { n: r.cycle.points })}）</span></p>
          </section>
          <section data-retro-cost>
            <h3 className="oaui-cat">{ot('retro.cost')}</h3>
            <p className="oaui-mono" title={`${r.cost.input_tokens} / ${r.cost.output_tokens}`}>
              {ot('cost.tokens', { input: compactTokens(r.cost.input_tokens), output: compactTokens(r.cost.output_tokens) })}
              {' ・ '}{ot('cost.reported', { usd: formatUsd(r.cost.reported_usd) })}
            </p>
          </section>
          <section data-retro-deliverables>
            <h3 className="oaui-cat">{ot('retro.deliverables', { n: r.deliverables.length })}</h3>
            {r.deliverables.length === 0 ? <p className="oaui-muted">{ot('retro.none')}</p> : (
              <ul>
                {r.deliverables.map((d) => (
                  <li key={`${d.doc_id}:${d.task_id}`}>
                    <Link href={paths.doc(ws, pid, d.doc_id)}>{d.title}</Link> <span className="oaui-mono">v{d.version}</span>
                    {d.task && <span className="oaui-muted"> ← <Link href={paths.task(ws, pid, d.task_id)}>{d.task}</Link></span>}
                  </li>
                ))}
              </ul>
            )}
          </section>
          <section data-retro-audit>
            <h3 className="oaui-cat">{ot('retro.audit', { n: r.audit.total })}</h3>
            <p className="oaui-muted">{Object.entries(r.audit.by_action).sort((a, b) => b[1] - a[1]).slice(0, 8).map(([a, n]) => `${auditName(a)} ${n}`).join(' ・ ')}</p>
            <ol className="oaui-retro-events">
              {r.audit.events.map((e, i) => (
                <li key={i}><time className="oaui-mono">{formatLocal(e.at)}</time> {auditName(e.action)} <span className="oaui-muted">{principalName(e.actor)}</span></li>
              ))}
            </ol>
          </section>
          <section data-retro-memo>
            <h3 className="oaui-cat">{ot('retro.memo')}{r.memo && <span className="oaui-muted oaui-mono"> v{r.memo.version}</span>}</h3>
            <textarea className="oaui-input" rows={6} value={memo} onChange={(e) => setDraft(e.target.value)} placeholder={ot('retro.memoPlaceholder')} name="retro-memo" />
            <div className="oaui-dialog-foot">
              <button className="oaui-btn" disabled={saving || draft === null} onClick={save} data-retro-save>{ot('docs.save')}</button>
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
