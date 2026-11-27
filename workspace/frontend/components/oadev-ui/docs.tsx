'use client';

/**
 * Documents (spec U6 §1) and knowledge (§2, B1: kept apart from documents).
 * Documents are the fork's registry (versions, the canonical copy); knowledge is
 * upstream's workspace knowledge base. Searching them is one path (§3): the
 * documents screen can include knowledge, and every hit says its kind.
 * Rights come from the API (can_edit / can_manage) and its answers (403 / 409).
 */
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Plus } from 'lucide-react';
import { MarkdownContent } from '@/components/chat/markdown-content';
import { ApiError } from '@/lib/api';
import {
  archiveDoc, createDoc, createKnowledge, docReferrers, docVersions, getDoc, getKnowledge, listDocs, listKnowledge,
  supersedeDoc, unifiedSearch, updateDoc, updateKnowledge, type DocMeta, type KnowledgeRow, type SearchHit,
} from '@/lib/oadev-ui/client';
import { formatStamp } from '@/lib/oadev-ui/format';
import { ot, type OtKey } from '@/lib/oadev-ui/i18n';
import { qk } from '@/lib/oadev-ui/keys';
import { paths } from '@/lib/oadev-ui/routes';
import { hitHref } from '@/lib/oadev-ui/u6';
import { useShell } from './shell-context';

export { hitHref };
import { errorText } from './task-actions';

const stamp = (s: string | null | undefined) => (s ? formatStamp(s) : '—');
const who = (s: string | null | undefined) => (s || '').replace(/^human:|^openagents:/, '');

function setParams(params: URLSearchParams, patch: Record<string, string | null>): string {
  const p = new URLSearchParams(params);
  for (const [k, v] of Object.entries(patch)) { if (v === null || v === '') p.delete(k); else p.set(k, v); }
  const qs = p.toString();
  return qs ? `?${qs}` : '?';
}

export function KindTag({ kind }: { kind: 'doc' | 'knowledge' }) {
  return <span className={`oaui-tag kind-${kind}`} data-kind={kind}>{ot(kind === 'doc' ? 'search.kind.doc' : 'search.kind.knowledge')}</span>;
}

// ------------------------------------------------------------------ documents: list

export function DocsScreen({ pid }: { pid: string }) {
  const { ws, scope } = useShell();
  const router = useRouter();
  const params = useSearchParams();
  const kind = params.get('kind') || '';
  const q = params.get('q') || '';
  const shared = params.get('shared') === '1';
  const all = params.get('all') === '1';
  const sel = params.get('sel');
  const [draft, setDraft] = useState(q);
  const [creating, setCreating] = useState(false);
  const list = useQuery({ queryKey: qk.docs(scope, pid, `${kind}|${q}|${shared}`), queryFn: () => listDocs(pid, { kind, q, shared }) });
  const mixed = useQuery({
    queryKey: qk.search(scope, q, pid, 'doc,knowledge'), enabled: all && q.length >= 2,
    queryFn: () => unifiedSearch(q, { project: pid }),
  });
  const docs = list.data?.docs ?? [];
  const canCreate = docs.length === 0 ? true : docs.some((d) => d.can_edit);
  const go = (patch: Record<string, string | null>) => router.replace(`${paths.docs(ws, pid)}${setParams(params, patch)}`, { scroll: false });
  return (
    <div className="oaui-screen" data-docs>
      <div className="oaui-center-head">
        <span>{ot('screen.docs')}</span>
        <div className="oaui-subtabs" role="tablist">
          {([['', 'docs.all'], ['reference', 'docs.kind.reference'], ['instruction', 'docs.kind.instruction']] as const).map(([k, l]) => (
            <button key={k || 'all'} role="tab" aria-selected={kind === k && !shared} className={kind === k && !shared ? 'on' : ''}
              onClick={() => go({ kind: k || null, shared: null, sel: null })}>{ot(l as OtKey)}</button>
          ))}
          <button role="tab" aria-selected={shared} className={shared ? 'on' : ''} data-shared-tab onClick={() => go({ shared: '1', kind: null, sel: null })}>{ot('docs.shared')}</button>
        </div>
        <Link className="oaui-link oaui-head-btn" href={paths.knowledge(ws)} data-to-knowledge>{ot('docs.findKnowledge')}</Link>
        {canCreate && !shared && (
          <button className="oaui-btn oaui-head-btn" data-new-doc onClick={() => setCreating(true)}><Plus size={14} />{ot('docs.new')}</button>
        )}
      </div>
      <form className="oaui-toolbar" onSubmit={(e) => { e.preventDefault(); go({ q: draft.trim() || null, sel: null }); }}>
        <input className="oaui-input oaui-search-input" value={draft} onChange={(e) => setDraft(e.target.value)} placeholder={ot('docs.search')} name="q" data-doc-search />
        <label className="oaui-check"><input type="checkbox" checked={all} data-include-knowledge onChange={(e) => go({ all: e.target.checked ? '1' : null })} />{ot('docs.includeKnowledge')}</label>
      </form>
      {creating && <DocEditor pid={pid} onClose={() => setCreating(false)} />}
      {all && q.length >= 2 ? (
        <SearchList hits={mixed.data?.hits} pid={pid} loading={mixed.isLoading} />
      ) : list.isLoading ? <div className="oaui-skeleton" /> : docs.length === 0 ? <div className="oaui-empty">{ot('docs.empty')}</div> : (
        <table className="oaui-table oaui-docs">
          <thead><tr><th>{ot('docs.title')}</th><th>{ot('docs.kind')}</th><th className="num">{ot('docs.version')}</th><th>{ot('docs.updatedBy')}</th><th>{ot('docs.updatedAt')}</th></tr></thead>
          <tbody>
            {docs.map((d) => (
              <tr key={d.id} className={sel === d.id ? 'sel' : ''} data-doc={d.id} onClick={() => go({ sel: d.id })}
                onDoubleClick={() => router.push(paths.doc(ws, pid, d.id))}>
                <td>
                  <Link href={paths.doc(ws, pid, d.id)} onClick={(e) => e.stopPropagation()}>{d.title}</Link>
                  {!d.is_current && <span className="oaui-chip warn">{ot('docs.superseded')}</span>}
                  {d.match?.snippet && <div className="oaui-muted oaui-snippet">{d.match.snippet}</div>}
                </td>
                <td>{ot(`docs.kind.${d.kind}` as OtKey)}</td>
                <td className="oaui-mono num">v{d.current_version}</td>
                <td className="oaui-ellipsis">{who(d.updated_by || d.created_by)}</td>
                <td className="oaui-mono">{stamp(d.updated_at || d.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

export function SearchList({ hits, pid, loading }: { hits?: SearchHit[]; pid?: string; loading?: boolean }) {
  const { ws } = useShell();
  if (loading || !hits) return <div className="oaui-skeleton" />;
  if (hits.length === 0) return <div className="oaui-empty">{ot('search.empty')}</div>;
  return (
    <ul className="oaui-hits" data-hits>
      {hits.map((h) => {
        const href = hitHref(ws, h, pid);
        return (
        <li key={`${h.kind}:${h.id}`} data-hit={h.kind}>
          <KindTag kind={h.kind} />
          {href ? <Link href={href} className="oaui-ellipsis">{h.title}</Link> : <span className="oaui-ellipsis">{h.title}</span>}
          <span className="oaui-muted oaui-ellipsis">{h.kind === 'doc' ? (h.shared ? ot('docs.shared') : h.where) : h.where || ''}</span>
          {h.snippet && <span className="oaui-muted oaui-snippet">{h.snippet}</span>}
        </li>
        );
      })}
    </ul>
  );
}

function DocEditor({ pid, doc, body, onClose }: { pid: string; doc?: DocMeta; body?: string; onClose: () => void }) {
  const { ws, scope } = useShell();
  const router = useRouter();
  const qc = useQueryClient();
  const [title, setTitle] = useState(doc?.title ?? '');
  const [kind, setKind] = useState<string>(doc?.kind ?? 'reference');
  const [text, setText] = useState(body ?? '');
  const [note, setNote] = useState('');
  // the version this edit started from: a live refresh must not move it, or a stale save would overwrite someone else's
  const [base] = useState(doc?.current_version ?? 0);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    if (!title.trim() || busy) return;
    setBusy(true);
    try {
      if (doc) {
        await updateDoc(doc.id, { expected_version: base, title: title.trim(), body: text, note: note.trim() || undefined });
        toast.success(ot('docs.saved'));
      } else {
        const r = await createDoc(pid, { kind, title: title.trim(), body: text, note: note.trim() || undefined });
        router.push(paths.doc(ws, pid, r.doc.id));
      }
      void qc.invalidateQueries({ queryKey: qk.project(scope, pid) });
      onClose();
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        toast.error(ot('docs.conflict'));
        void qc.invalidateQueries({ queryKey: qk.project(scope, pid) });
        onClose();
      } else toast.error(ot('dialog.failed', { why: errorText(e) }));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="oaui-editor" data-doc-editor>
      <div className="oaui-field-row">
        <label className="oaui-field">{ot('docs.title')}<input className="oaui-input" value={title} onChange={(e) => setTitle(e.target.value)} name="title" /></label>
        {!doc && (
          <label className="oaui-field">{ot('docs.kind')}
            <select className="oaui-select" value={kind} onChange={(e) => setKind(e.target.value)} name="kind">
              <option value="reference">{ot('docs.kind.reference')}</option>
              <option value="instruction">{ot('docs.kind.instruction')}</option>
            </select>
          </label>
        )}
      </div>
      <label className="oaui-field">{ot('docs.body')}<textarea className="oaui-input oaui-textarea" rows={14} value={text} onChange={(e) => setText(e.target.value)} name="body" /></label>
      <label className="oaui-field">{ot('docs.note')}<input className="oaui-input" value={note} onChange={(e) => setNote(e.target.value)} name="note" /></label>
      <div className="oaui-dialog-foot">
        <button className="oaui-link" onClick={onClose}>{ot('dialog.cancel')}</button>
        <button className="oaui-btn" disabled={busy || !title.trim()} onClick={save} data-submit>{ot(doc ? 'docs.saveVersion' : 'docs.create')}</button>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ documents: one

const DOC_TABS = ['body', 'versions', 'referrers'] as const;

export function useDoc(pid: string, doc: string, v?: number) {
  const { scope } = useShell();
  return useQuery({ queryKey: qk.doc(scope, pid, doc, v ?? 'current'), queryFn: () => getDoc(doc, v) });
}

export function DocScreen({ pid, doc }: { pid: string; doc: string }) {
  const { ws } = useShell();
  const params = useSearchParams();
  const tab = (DOC_TABS as readonly string[]).includes(params.get('tab') || '') ? params.get('tab') as (typeof DOC_TABS)[number] : 'body';
  const v = parseInt(params.get('v') || '', 10) || undefined;
  const q = useDoc(pid, doc, v);
  const [editing, setEditing] = useState(false);
  const d = q.data;
  if (q.isError) return <div className="oaui-screen"><div className="oaui-center-head">{ot('screen.notFound')}</div></div>;
  return (
    <div className="oaui-screen" data-doc-screen={doc}>
      <div className="oaui-center-head oaui-ellipsis" data-doc-title>{d?.doc.title ?? ''}</div>
      {!d ? <div className="oaui-skeleton" /> : (
        <div className="oaui-detail">
          <div className="oaui-crumbs"><Link href={paths.docs(ws, pid)}>{ot('screen.docs')}</Link></div>
          {d.doc.latest && (
            <p className="oaui-notice" data-superseded>
              {ot('docs.supersededBy', { title: d.doc.latest.title })} <Link href={paths.doc(ws, pid, d.doc.latest.id)}>{ot('docs.openLatest')}</Link>
            </p>
          )}
          {v && v !== d.doc.current_version && (
            <p className="oaui-notice" data-old-version>{ot('docs.oldVersion', { v, current: d.doc.current_version })} <Link href={paths.doc(ws, pid, doc)}>{ot('docs.openCurrent')}</Link></p>
          )}
          <div className="oaui-tabs" role="tablist">
            {DOC_TABS.map((t) => (
              <Link key={t} role="tab" aria-selected={tab === t} className={tab === t ? 'on' : ''} href={paths.doc(ws, pid, doc, { tab: t })} data-tab={t}>
                {ot(`docs.tab.${t}` as OtKey)}
              </Link>
            ))}
            {tab === 'body' && d.doc.can_edit && !editing && !v && <button className="oaui-link" data-edit-doc onClick={() => setEditing(true)}>{ot('docs.edit')}</button>}
          </div>
          {tab === 'body' && (editing ? <DocEditor pid={pid} doc={d.doc} body={d.body} onClose={() => setEditing(false)} /> : (
            <article className="oaui-doc-body" data-doc-body data-version={d.version.version}>
              {d.doc.format === 'text' ? <pre>{d.body}</pre> : <MarkdownContent content={d.body} agentNames={[]} />}
            </article>
          ))}
          {tab === 'versions' && <Versions pid={pid} doc={doc} />}
          {tab === 'referrers' && <Referrers doc={doc} />}
        </div>
      )}
    </div>
  );
}

function Versions({ pid, doc }: { pid: string; doc: string }) {
  const { ws, scope } = useShell();
  const q = useQuery({ queryKey: qk.doc(scope, pid, doc, 'versions'), queryFn: () => docVersions(doc) });
  if (!q.data) return <div className="oaui-skeleton" />;
  return (
    <table className="oaui-table" data-versions>
      <thead><tr><th>{ot('docs.version')}</th><th>{ot('docs.title')}</th><th>{ot('docs.note')}</th><th>{ot('docs.updatedBy')}</th><th>{ot('docs.updatedAt')}</th></tr></thead>
      <tbody>
        {q.data.versions.map((v) => (
          <tr key={v.version} data-version-row={v.version}>
            <td className="oaui-mono"><Link href={paths.doc(ws, pid, doc, { v: String(v.version) })}>v{v.version}</Link></td>
            <td>{v.title}</td><td className="oaui-muted">{v.note ?? ''}</td><td>{who(v.created_by)}</td><td className="oaui-mono">{stamp(v.created_at)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Referrers({ doc }: { doc: string }) {
  const { scope } = useShell();
  const q = useQuery({ queryKey: [...qk.knowledge(scope), 'referrers', doc], queryFn: () => docReferrers(doc) });
  if (!q.data) return <div className="oaui-skeleton" />;
  if (q.data.referrers.length === 0) return <p className="oaui-muted">{ot('docs.noReferrers')}</p>;
  return (
    <table className="oaui-table" data-referrers>
      <tbody>
        {q.data.referrers.map((r) => (
          <tr key={r.id}>
            <td>{ot(`docs.from.${r.from_kind}` as OtKey)}</td>
            <td>{r.missing ? <span className="oaui-muted">{ot('docs.missing')}</span> : r.from?.label}</td>
            <td className="oaui-muted">{r.relation ?? ''}{r.pinned_version ? ` v${r.pinned_version}` : ''}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Right panel: a selected row (list) or the open document (detail). */
export function DocPanel({ pid, doc }: { pid: string; doc: string }) {
  const { ws, scope } = useShell();
  const qc = useQueryClient();
  const router = useRouter();
  const q = useDoc(pid, doc);
  const refs = useQuery({ queryKey: [...qk.knowledge(scope), 'referrers', doc], queryFn: () => docReferrers(doc) });
  const [busy, setBusy] = useState(false);
  const d = q.data?.doc;
  if (!d) return <div className="oaui-panel-body">{q.isError ? <p className="oaui-muted">{ot('screen.notFound')}</p> : <div className="oaui-skeleton" />}</div>;
  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    try { await fn(); void qc.invalidateQueries({ queryKey: qk.project(scope, pid) }); }
    catch (e) { toast.error(ot('dialog.failed', { why: errorText(e) })); }
    finally { setBusy(false); }
  };
  return (
    <div className="oaui-panel-body" data-doc-panel={doc}>
      <p className="oaui-panel-title"><Link href={paths.doc(ws, pid, doc)}>{d.title}</Link></p>
      <table className="oaui-table oaui-kv">
        <tbody>
          <tr><th>{ot('docs.kind')}</th><td>{ot(`docs.kind.${d.kind}` as OtKey)}</td></tr>
          <tr><th>{ot('docs.version')}</th><td className="oaui-mono">v{d.current_version}</td></tr>
          <tr><th>{ot('docs.tags')}</th><td>{d.tags.join('、') || '—'}</td></tr>
          <tr><th>{ot('docs.referrers')}</th><td className="oaui-mono" data-referrer-count>{refs.data?.referrers.length ?? '…'}</td></tr>
          <tr><th>{ot('docs.updatedAt')}</th><td className="oaui-mono">{stamp(d.updated_at || d.created_at)}</td></tr>
        </tbody>
      </table>
      {d.latest && <p className="oaui-notice">{ot('docs.supersededBy', { title: d.latest.title })}</p>}
      <p><Link className="oaui-btn" href={paths.doc(ws, pid, doc)} data-open-doc>{ot('docs.open')}</Link></p>
      {d.can_manage && d.status === 'active' && (
        <div className="oaui-panel-actions">
          {d.superseded_by ? (
            <button className="oaui-link" disabled={busy} onClick={() => act(() => supersedeDoc(doc, null))}>{ot('docs.unsupersede')}</button>
          ) : (
            <button className="oaui-link" disabled={busy} data-supersede onClick={() => {
              const by = window.prompt(ot('docs.supersedePrompt'));
              if (by) void act(() => supersedeDoc(doc, by.trim()));
            }}>{ot('docs.supersede')}</button>
          )}
          <button className="oaui-link danger" disabled={busy} data-archive onClick={() => {
            if (window.confirm(ot('docs.archiveConfirm'))) void act(async () => { await archiveDoc(doc); router.replace(paths.docs(ws, pid)); });
          }}>{ot('docs.archive')}</button>
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ knowledge

export function useKnowledgeList() {
  const { scope } = useShell();
  return useQuery({ queryKey: qk.knowledge(scope), queryFn: listKnowledge, staleTime: 15_000 });
}

export function KnowledgeScreen() {
  const { ws, scope } = useShell();
  const router = useRouter();
  const params = useSearchParams();
  const q = params.get('q') || '';
  const folder = params.get('folder') || '';
  const sel = params.get('sel');
  const [draft, setDraft] = useState(q);
  const [creating, setCreating] = useState(false);
  const list = useKnowledgeList();
  const hits = useQuery({ queryKey: qk.search(scope, q, '', 'knowledge'), enabled: q.length >= 2, queryFn: () => unifiedSearch(q, { kinds: 'knowledge', limit: 50 }) });
  const go = (patch: Record<string, string | null>) => router.replace(`${paths.knowledge(ws)}${setParams(params, patch)}`, { scroll: false });
  const all = list.data?.entries ?? [];
  const folders = [...new Set(all.map((e) => e.folder_path).filter(Boolean))].sort();
  const ids = q.length >= 2 ? new Set((hits.data?.hits ?? []).map((h) => h.id)) : null;
  const rows = all.filter((e) => (!folder || e.folder_path === folder) && (!ids || ids.has(e.id)));
  return (
    <div className="oaui-screen" data-knowledge>
      <div className="oaui-center-head">
        <span>{ot('screen.knowledge')}</span>
        <button className="oaui-btn oaui-head-btn" data-new-knowledge onClick={() => setCreating(true)}><Plus size={14} />{ot('knowledge.new')}</button>
      </div>
      <form className="oaui-toolbar" onSubmit={(e) => { e.preventDefault(); go({ q: draft.trim() || null, sel: null }); }}>
        <input className="oaui-input oaui-search-input" value={draft} onChange={(e) => setDraft(e.target.value)} placeholder={ot('knowledge.search')} name="q" data-knowledge-search />
        <select className="oaui-select" value={folder} onChange={(e) => go({ folder: e.target.value || null })} aria-label={ot('knowledge.folder')}>
          <option value="">{ot('knowledge.allFolders')}</option>
          {folders.map((f) => <option key={f} value={f}>{f}</option>)}
        </select>
      </form>
      <p className="oaui-muted oaui-hint-line">{ot('knowledge.what')}</p>
      {creating && <KnowledgeEditor onClose={() => setCreating(false)} />}
      {list.isLoading ? <div className="oaui-skeleton" /> : rows.length === 0 ? <div className="oaui-empty">{ot('knowledge.empty')}</div> : (
        <table className="oaui-table">
          <thead><tr><th>{ot('docs.title')}</th><th>{ot('knowledge.folder')}</th><th>{ot('knowledge.visibility')}</th><th>{ot('docs.updatedBy')}</th><th>{ot('docs.updatedAt')}</th></tr></thead>
          <tbody>
            {rows.map((e) => (
              <tr key={e.id} className={sel === e.id ? 'sel' : ''} data-knowledge-row={e.id} onClick={() => go({ sel: e.id })}
                onDoubleClick={() => router.push(paths.knowledgeEntry(ws, e.id))}>
                <td><Link href={paths.knowledgeEntry(ws, e.id)} onClick={(ev) => ev.stopPropagation()}>{e.title}</Link>
                  {e.description && <div className="oaui-muted oaui-snippet">{e.description}</div>}</td>
                <td>{e.folder_path || '—'}</td>
                <td>{ot(e.effective_visibility === 'private' ? 'knowledge.private' : 'knowledge.public')}</td>
                <td className="oaui-ellipsis">{who(e.updated_by || e.created_by)}</td>
                <td className="oaui-mono">{stamp(e.updated_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

function KnowledgeEditor({ entry, onClose }: { entry?: KnowledgeRow; onClose: () => void }) {
  const { ws, scope } = useShell();
  const router = useRouter();
  const qc = useQueryClient();
  const [title, setTitle] = useState(entry?.title ?? '');
  const [folder, setFolder] = useState(entry?.folder_path ?? '');
  const [description, setDescription] = useState(entry?.description ?? '');
  const [content, setContent] = useState(entry?.content ?? '');
  const [visibility, setVisibility] = useState(entry?.visibility ?? 'public');
  const [busy, setBusy] = useState(false);
  const save = async () => {
    if (!title.trim() || busy) return;
    setBusy(true);
    try {
      const body = { title: title.trim(), content, description: description.trim() || undefined, folder_path: folder.trim(), visibility };
      const r = entry ? await updateKnowledge(entry.id, body) : await createKnowledge(body);
      void qc.invalidateQueries({ queryKey: qk.knowledge(scope) });
      void qc.invalidateQueries({ queryKey: [...qk.all(scope), 'search'] });
      onClose();
      if (!entry) router.push(paths.knowledgeEntry(ws, r.id));
    } catch (e) {
      toast.error(ot('dialog.failed', { why: errorText(e) }));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="oaui-editor" data-knowledge-editor>
      <div className="oaui-field-row">
        <label className="oaui-field">{ot('docs.title')}<input className="oaui-input" value={title} onChange={(e) => setTitle(e.target.value)} name="title" /></label>
        <label className="oaui-field">{ot('knowledge.folder')}<input className="oaui-input" value={folder} onChange={(e) => setFolder(e.target.value)} name="folder" /></label>
        <label className="oaui-field">{ot('knowledge.visibility')}
          <select className="oaui-select" value={visibility} onChange={(e) => setVisibility(e.target.value)} name="visibility">
            <option value="public">{ot('knowledge.public')}</option>
            <option value="private">{ot('knowledge.private')}</option>
          </select>
        </label>
      </div>
      <label className="oaui-field">{ot('knowledge.description')}<input className="oaui-input" value={description} onChange={(e) => setDescription(e.target.value)} name="description" /></label>
      <label className="oaui-field">{ot('docs.body')}<textarea className="oaui-input oaui-textarea" rows={12} value={content} onChange={(e) => setContent(e.target.value)} name="content" /></label>
      <div className="oaui-dialog-foot">
        <button className="oaui-link" onClick={onClose}>{ot('dialog.cancel')}</button>
        <button className="oaui-btn" disabled={busy || !title.trim()} onClick={save} data-submit>{ot(entry ? 'docs.save' : 'docs.create')}</button>
      </div>
    </div>
  );
}

export function KnowledgeEntryScreen({ id }: { id: string }) {
  const { ws, scope } = useShell();
  const q = useQuery({ queryKey: qk.knowledgeEntry(scope, id), queryFn: () => getKnowledge(id) });
  const [editing, setEditing] = useState(false);
  const e = q.data;
  return (
    <div className="oaui-screen" data-knowledge-entry={id}>
      <div className="oaui-center-head oaui-ellipsis">{e?.title ?? ''}</div>
      {q.isError ? <div className="oaui-empty">{ot('knowledge.noAccess')}</div> : !e ? <div className="oaui-skeleton" /> : (
        <div className="oaui-detail">
          <div className="oaui-crumbs"><Link href={paths.knowledge(ws)}>{ot('screen.knowledge')}</Link>{e.folder_path ? ` ＞ ${e.folder_path}` : ''}</div>
          <p className="oaui-muted">
            <span className="oaui-tag kind-knowledge">{ot('search.kind.knowledge')}</span>{' '}
            {ot(e.effective_visibility === 'private' ? 'knowledge.private' : 'knowledge.public')} ・ {who(e.updated_by || e.created_by)} ・ {stamp(e.updated_at)}
            {!editing && <button className="oaui-link" data-edit-knowledge onClick={() => setEditing(true)}>{ot('docs.edit')}</button>}
          </p>
          {e.description && <p className="oaui-note">{e.description}</p>}
          {editing ? <KnowledgeEditor entry={e} onClose={() => { setEditing(false); void q.refetch(); }} /> : (
            <article className="oaui-doc-body" data-knowledge-body><MarkdownContent content={e.content ?? ''} agentNames={[]} /></article>
          )}
        </div>
      )}
    </div>
  );
}

export function KnowledgePanel() {
  const { ws } = useShell();
  const sel = useSearchParams().get('sel');
  const list = useKnowledgeList();
  const e = list.data?.entries.find((x) => x.id === sel);
  if (!e) return <div className="oaui-panel-body">{list.isLoading ? <div className="oaui-skeleton" /> : null}</div>;
  return (
    <div className="oaui-panel-body" data-knowledge-panel={e.id}>
      <p className="oaui-panel-title">{e.title}</p>
      <p className="oaui-muted"><span className="oaui-tag kind-knowledge">{ot('search.kind.knowledge')}</span> {e.folder_path || '—'}</p>
      {e.description && <p>{e.description}</p>}
      <p className="oaui-muted">{who(e.owner_label || e.created_by)} ・ {stamp(e.updated_at)}</p>
      <p><Link className="oaui-btn" href={paths.knowledgeEntry(ws, e.id)} data-open-knowledge>{ot('docs.open')}</Link></p>
    </div>
  );
}
