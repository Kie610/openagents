'use client';

/**
 * Project Issues (spec U3-U4 §3; Kie's decision (a): GitHub, read-only).
 * Repository tabs, open / closed, the rows; selecting a row opens its preview
 * (B2) with "start" (the Issue-linked task) or, once started, the task panel.
 * Without a GitHub token the screen says so and keeps working: started issues
 * are listed from their tasks, and an issue can be started by its number.
 */
import Link from 'next/link';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog';
import { listIssues, patchProject, startIssue, type IssueRow } from '@/lib/oadev-ui/client';
import { ot } from '@/lib/oadev-ui/i18n';
import { qk } from '@/lib/oadev-ui/keys';
import { paths } from '@/lib/oadev-ui/routes';
import { age, label } from '@/lib/oadev-ui/tasks';
import { useShell } from './shell-context';
import { useFallbackInterval } from './shell-context';
import { useProjectDetail } from './queries';
import { errorText } from './task-actions';
import { TaskPanel } from './task-detail';

const rowId = (i: { repo: string; number: number }) => `${i.repo}#${i.number}`;

function useIssues(pid: string) {
  const { scope } = useShell();
  const params = useSearchParams();
  const repo = params.get('repo') || undefined;
  const state = params.get('state') || 'open';
  const poll = useFallbackInterval(60_000);
  const q = useQuery({ queryKey: qk.issues(scope, pid, { repo, state }), queryFn: () => listIssues(pid, { repo, state }), refetchInterval: poll, staleTime: 30_000 });
  return { q, repo, state, params };
}

function hrefWith(params: URLSearchParams, patch: Record<string, string | null>): string {
  const p = new URLSearchParams(params);
  for (const [k, v] of Object.entries(patch)) { if (v === null) p.delete(k); else p.set(k, v); }
  const qs = p.toString();
  return qs ? `?${qs}` : '?';
}

export function IssuesScreen({ pid }: { pid: string }) {
  const { q, repo, state, params } = useIssues(pid);
  const detail = useProjectDetail(pid);
  const sel = params.get('sel');
  const d = q.data;
  const [byNumber, setByNumber] = useState(false);
  return (
    <div className="oaui-screen" data-issues>
      <div className="oaui-center-head">
        <span>{ot('screen.issues')}</span>
        <div className="oaui-subtabs" role="tablist">
          {(d?.repos ?? []).length > 1 && (
            <Link role="tab" aria-selected={!repo} className={!repo ? 'on' : ''} href={hrefWith(params, { repo: null, sel: null })}>{ot('inbox.all')}</Link>
          )}
          {(d?.repos ?? []).map((r) => (
            <Link key={r} role="tab" aria-selected={repo === r} className={repo === r ? 'on' : ''} href={hrefWith(params, { repo: r, sel: null })} data-repo-tab={r}>{r}</Link>
          ))}
        </div>
        {detail.data?.can_edit && <Link className="oaui-link oaui-head-btn" href={hrefWith(params, { new: 'repos' })} scroll={false} data-set-repos>{ot('issues.setRepos')}</Link>}
      </div>
      <div className="oaui-toolbar">
        {(['open', 'closed'] as const).map((s) => (
          <Link key={s} href={hrefWith(params, { state: s, sel: null })} className={`oaui-link${state === s ? ' on' : ''}`}>{ot(`issues.state.${s}`)}</Link>
        ))}
        {(d?.repos ?? []).length > 0 && <button className="oaui-link" onClick={() => setByNumber(true)} data-by-number>{ot('issues.byNumber')}</button>}
      </div>
      {d && !d.connected && <div className="oaui-notice" data-not-connected>{ot('issues.notConnected')}</div>}
      {d && d.errors.map((e) => <div key={e.repo} className="oaui-notice">{ot('issues.repoError', { repo: e.repo, status: e.status ?? '—' })}</div>)}
      {q.isLoading ? <div className="oaui-skeleton" /> : d && d.repos.length === 0 ? <div className="oaui-empty">{ot('issues.noRepos')}</div>
        : (d?.items ?? []).length === 0 ? <div className="oaui-empty">{ot('issues.empty')}</div> : (
        <ul className="oaui-inbox" role="listbox">
          {(d?.items ?? []).map((i) => (
            <li key={rowId(i)} role="option" aria-selected={sel === rowId(i)} className={sel === rowId(i) ? 'sel' : ''} data-issue={rowId(i)}>
              <Link href={hrefWith(params, { sel: rowId(i) })} scroll={false} className="oaui-issue-link">
                <span className="oaui-mono">#{i.number}</span>
                <span className="oaui-inbox-what oaui-ellipsis">{i.title}</span>
                <span className="oaui-chips">{i.labels.map((l) => <span key={l} className="oaui-chip">{l}</span>)}</span>
                {i.task ? <span className="oaui-chip" data-started>{ot('issues.started', { status: label('status', i.task.status) })}</span> : <span />}
                <span className="oaui-mono oaui-muted">{age(i.created_at)}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
      {byNumber && <StartDialog pid={pid} repos={d?.repos ?? []} onClose={() => setByNumber(false)} />}
    </div>
  );
}

function StartDialog({ pid, repos, issue, onClose }: { pid: string; repos: string[]; issue?: IssueRow; onClose: () => void }) {
  const { ws, scope } = useShell();
  const router = useRouter();
  const qc = useQueryClient();
  const members = useProjectDetail(pid).data?.members ?? [];
  const [key] = useState(() => (typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID() : `k-${Date.now()}`));
  const [repo, setRepo] = useState(issue?.repo ?? repos[0] ?? '');
  const [number, setNumber] = useState(issue ? String(issue.number) : '');
  const [title, setTitle] = useState(issue?.title ?? '');
  const [member, setMember] = useState('');
  const [own, setOwn] = useState(true);
  const [busy, setBusy] = useState(false);
  const n = parseInt(number, 10);
  const submit = async () => {
    if (!member || !repo || !(n > 0) || busy) return;
    setBusy(true);
    try {
      const r = await startIssue(pid, { repo, number: n, member_id: member, title: title.trim() || undefined, create_channel: own, client_request_id: key });
      void qc.invalidateQueries({ queryKey: qk.project(scope, pid) });
      onClose();
      router.push(paths.task(ws, pid, r.task.id));
    } catch (e) {
      toast.error(ot('dialog.failed', { why: errorText(e) }));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className="oaui oaui-dialog" data-dialog="start-issue">
        <DialogTitle>{ot('issues.start')}</DialogTitle>
        {!issue && (
          <div className="oaui-field-row">
            <label className="oaui-field">repo
              <select className="oaui-select" value={repo} onChange={(e) => setRepo(e.target.value)} name="repo">
                {repos.map((r) => <option key={r} value={r}>{r}</option>)}
              </select>
            </label>
            <label className="oaui-field">{ot('issues.number')}
              <input className="oaui-input" inputMode="numeric" value={number} onChange={(e) => setNumber(e.target.value.replace(/\D/g, ''))} name="number" />
            </label>
          </div>
        )}
        <label className="oaui-field">{ot('task.title')}
          <input className="oaui-input" value={title} onChange={(e) => setTitle(e.target.value)} name="title" placeholder={`${repo}#${number}`} />
        </label>
        <label className="oaui-field">{ot('task.assignee')}
          <select className="oaui-select" value={member} onChange={(e) => setMember(e.target.value)} name="member">
            <option value="">—</option>
            {members.map((m) => <option key={m.id} value={m.id}>{m.display_name || m.ref}</option>)}
          </select>
        </label>
        <label className="oaui-check"><input type="checkbox" checked={own} onChange={(e) => setOwn(e.target.checked)} />{ot('task.ownChannel')}</label>
        <div className="oaui-dialog-foot">
          <button className="oaui-link" onClick={onClose}>{ot('dialog.cancel')}</button>
          <button className="oaui-btn" disabled={!member || !(n > 0) || busy} onClick={submit} data-submit>{ot('issues.start')}</button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** Right panel of the Issues screen: the selected issue, started or not. */
export function IssuePreview({ pid }: { pid: string }) {
  const { q, params } = useIssues(pid);
  const sel = params.get('sel');
  const it = q.data?.items.find((i) => rowId(i) === sel);
  const [starting, setStarting] = useState(false);
  if (!it) return null;
  if (it.task) {
    return (
      <div data-issue-preview={sel}>
        <div className="oaui-panel-body">
          <p className="oaui-panel-title">#{it.number} {it.title}</p>
          {it.url && <a className="oaui-link" href={it.url} target="_blank" rel="noreferrer">{ot('issues.openGithub')}</a>}
        </div>
        <TaskPanel pid={pid} tid={it.task.id} />
      </div>
    );
  }
  return (
    <div className="oaui-panel-body" data-issue-preview={sel}>
      <p className="oaui-panel-title">#{it.number} {it.title}</p>
      <p className="oaui-muted">{[it.repo, it.user, age(it.created_at)].filter(Boolean).join(' ・ ')}</p>
      {it.excerpt && <blockquote className="oaui-excerpt">{it.excerpt}</blockquote>}
      <div className="oaui-actions">
        <button className="oaui-btn" onClick={() => setStarting(true)} data-start>{ot('issues.start')}</button>
        {it.url && <a className="oaui-link" href={it.url} target="_blank" rel="noreferrer">{ot('issues.openGithub')}</a>}
      </div>
      {starting && <StartDialog pid={pid} repos={q.data?.repos ?? []} issue={it} onClose={() => setStarting(false)} />}
    </div>
  );
}

/** Owners set the project's repositories (?new=repos). */
export function ReposDialog({ pid }: { pid: string }) {
  const { scope } = useShell();
  const qc = useQueryClient();
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const detail = useProjectDetail(pid);
  const [text, setText] = useState<string | null>(null);
  const value = text ?? (detail.data?.repos ?? []).join('\n');
  const close = () => { const p = new URLSearchParams(params); p.delete('new'); router.replace(`${pathname}?${p}`, { scroll: false }); };
  const save = async () => {
    try {
      await patchProject(pid, { repos: value.split(/\s+/).map((s) => s.trim()).filter(Boolean) });
      void qc.invalidateQueries({ queryKey: qk.project(scope, pid) });
      close();
    } catch (e) {
      toast.error(ot('dialog.failed', { why: errorText(e) }));
    }
  };
  if (detail.isSuccess && !detail.data.can_edit) return null;
  return (
    <Dialog open onOpenChange={(o) => { if (!o) close(); }}>
      <DialogContent className="oaui oaui-dialog" data-dialog="repos">
        <DialogTitle>{ot('issues.setRepos')}</DialogTitle>
        <textarea className="oaui-input oaui-mono" rows={5} value={value} onChange={(e) => setText(e.target.value)} placeholder="owner/name" name="repos" />
        <p className="oaui-muted">{ot('issues.reposHint')}</p>
        <div className="oaui-dialog-foot">
          <button className="oaui-link" onClick={close}>{ot('dialog.cancel')}</button>
          <button className="oaui-btn" onClick={save} data-submit>{ot('dialog.ok')}</button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
