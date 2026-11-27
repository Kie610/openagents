'use client';

/**
 * A task's deliverables (E2E supplement 4, 2026-11-27): the documents a task
 * produced, as references with relation "deliverable" (prototype 5 doc-references).
 * Listed with their current version and a link into 資料; a new document can be
 * written here, or an existing one of the project picked, and registered.
 */
import Link from 'next/link';
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { addDeliverable, createDoc, listDocs, type DocRef } from '@/lib/oadev-ui/client';
import { ot } from '@/lib/oadev-ui/i18n';
import { qk } from '@/lib/oadev-ui/keys';
import { paths } from '@/lib/oadev-ui/routes';
import { useShell } from './shell-context';
import { Skel } from './skel';
import { errorText } from './task-actions';

export function Deliverables({ pid, tid, list, loading }: { pid: string; tid: string; list: DocRef[]; loading: boolean }) {
  const { ws, scope } = useShell();
  const qc = useQueryClient();
  const [adding, setAdding] = useState(false);
  const [mode, setMode] = useState<'new' | 'existing'>('new');
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [pick, setPick] = useState('');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const docs = useQuery({ queryKey: qk.docs(scope, pid, 'deliverable-pick'), queryFn: () => listDocs(pid), enabled: adding && mode === 'existing' });
  const save = async () => {
    if (busy) return;
    setBusy(true);
    try {
      let docId = pick;
      if (mode === 'new') {
        const d = await createDoc(pid, { kind: 'reference', title: title.trim(), body, note: ot('deliv.madeFor') });
        docId = d.doc.id;
      }
      await addDeliverable(tid, docId, note.trim() || undefined);
      void qc.invalidateQueries({ queryKey: qk.project(scope, pid) });
      setAdding(false); setTitle(''); setBody(''); setPick(''); setNote('');
      toast.success(ot('deliv.added'));
    } catch (e) { toast.error(ot('dialog.failed', { why: errorText(e) })); } finally { setBusy(false); }
  };
  const ready = mode === 'new' ? !!title.trim() : !!pick;
  return (
    <div data-deliverables>
      {loading ? null : list.length === 0 ? <p className="oaui-muted">{ot('detail.noDeliverables')}</p> : (
        <table className="oaui-table">
          <tbody>
            {list.map((r) => (
              <tr key={r.id} data-deliverable={r.to_doc_id}>
                <td><Link href={paths.doc(ws, pid, r.to_doc_id)}>{r.to?.title ?? <Skel w="8em" />}</Link></td>
                <td className="oaui-mono">{r.to && 'current_version' in r.to ? `v${(r.to as { current_version?: number }).current_version}` : ''}</td>
                <td>{r.to_is_current === false ? <span className="oaui-chip warn">{ot('docs.superseded')}</span> : null}</td>
                <td className="oaui-muted">{r.note ?? ''}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {!adding ? <button className="oaui-link" onClick={() => setAdding(true)} data-add-deliverable>{ot('deliv.add')}</button> : (
        <div className="oaui-editor" data-deliverable-form>
          <div className="oaui-tabs" role="tablist">
            {(['new', 'existing'] as const).map((m) => (
              <button key={m} role="tab" aria-selected={mode === m} className={mode === m ? 'on' : ''} onClick={() => setMode(m)} data-deliv-mode={m}>{ot(`deliv.${m}`)}</button>
            ))}
          </div>
          {mode === 'new' ? (
            <>
              <label className="oaui-field">{ot('docs.title')}<input className="oaui-input" value={title} onChange={(e) => setTitle(e.target.value)} name="title" /></label>
              <label className="oaui-field">{ot('docs.body')}<textarea className="oaui-input oaui-textarea" rows={8} value={body} onChange={(e) => setBody(e.target.value)} name="body" /></label>
            </>
          ) : (
            <label className="oaui-field">{ot('deliv.pick')}
              <select className="oaui-select" value={pick} onChange={(e) => setPick(e.target.value)} name="doc">
                <option value="">—</option>
                {(docs.data?.docs ?? []).map((d) => <option key={d.id} value={d.id}>{d.title}（v{d.current_version}）</option>)}
              </select>
            </label>
          )}
          <label className="oaui-field">{ot('team.note')}<input className="oaui-input" value={note} onChange={(e) => setNote(e.target.value)} name="note" /></label>
          <div className="oaui-dialog-foot">
            <button className="oaui-link" onClick={() => setAdding(false)}>{ot('dialog.cancel')}</button>
            <button className="oaui-btn" disabled={busy || !ready} onClick={save} data-submit>{ot('deliv.register')}</button>
          </div>
        </div>
      )}
    </div>
  );
}
