'use client';

/**
 * Creation dialogs, opened by the URL (?new=task / ?new=project) so a reload
 * comes back to them (spec §2, §0 rail).
 *
 * Request a task: the idempotency key is fixed when the dialog opens, so a
 * double click or a retry after a network error makes one task and one
 * channel (U1 condition ③). A 409 means the same key was used for a different
 * body: a new key is made and the person sends again.
 */
import { useRouter, useSearchParams, usePathname } from 'next/navigation';
import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog';
import { ApiError } from '@/lib/api';
import { createProject, createTask, patchProject, type ProjectBrief } from '@/lib/oadev-ui/client';
import { MAX_LABEL_LEN, PROJECT_COLORS } from '@/lib/oadev-ui/u11';
import { ProjectIcon } from './project-icon';
import { ot } from '@/lib/oadev-ui/i18n';
import { qk } from '@/lib/oadev-ui/keys';
import { paths } from '@/lib/oadev-ui/routes';
import { useShell } from './shell-context';
import { useProjectDetail, useSidebar } from './queries';
import { errorText } from './task-actions';

function newKey(): string {
  return typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID() : `k-${Date.now()}-${Math.random()}`;
}

function useClose() {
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

export function NewTaskDialog({ pid }: { pid: string }) {
  const { ws, scope } = useShell();
  const router = useRouter();
  const qc = useQueryClient();
  const close = useClose();
  const detail = useProjectDetail(pid);
  const side = useSidebar(pid);
  const [key, setKey] = useState(newKey);
  const [title, setTitle] = useState('');
  const [member, setMember] = useState('');
  const [note, setNote] = useState('');
  const [own, setOwn] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const members = detail.data?.members ?? [];
  const taskCategory = side.data?.categories.find((c) => c.name === 'タスク');

  const submit = async () => {
    if (!title.trim() || !member || busy) { if (!member) setError(ot('task.pickAssignee')); return; }
    setBusy(true);
    setError(null);
    try {
      const r = await createTask(pid, {
        title: title.trim(), member_id: member, note: note.trim() || undefined, create_channel: own,
        category_id: own ? taskCategory?.id ?? null : null, client_request_id: key,
      });
      void qc.invalidateQueries({ queryKey: qk.project(scope, pid) });
      router.replace(paths.task(ws, pid, r.task.id));
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) { setKey(newKey()); setError(ot('task.conflict')); }
      else setError(`${ot('task.failed')}: ${errorText(e)}`);   // same key: sending again cannot make a second task
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open onOpenChange={(o) => { if (!o) close(); }}>
      <DialogContent className="oaui oaui-dialog" data-dialog="new-task">
        <DialogTitle>{ot('task.new')}</DialogTitle>
        <label className="oaui-field">{ot('task.title')}
          <input className="oaui-input" value={title} onChange={(e) => setTitle(e.target.value)} name="title" autoFocus />
        </label>
        <label className="oaui-field">{ot('task.assignee')}
          <select className="oaui-select" value={member} onChange={(e) => setMember(e.target.value)} name="member">
            <option value="">—</option>
            {members.map((m) => <option key={m.id} value={m.id}>{m.display_name || m.ref}{m.kind === 'agent' ? '（エージェント）' : ''}</option>)}
          </select>
        </label>
        <label className="oaui-field">{ot('task.note')}
          <textarea className="oaui-input" rows={3} value={note} onChange={(e) => setNote(e.target.value)} name="note" />
        </label>
        <label className="oaui-check"><input type="checkbox" checked={own} onChange={(e) => setOwn(e.target.checked)} />{ot('task.ownChannel')}</label>
        {error && <p className="oaui-error" role="alert">{error}</p>}
        <div className="oaui-dialog-foot">
          <button className="oaui-link" onClick={close}>{ot('dialog.cancel')}</button>
          <button className="oaui-btn" disabled={busy || !title.trim()} onClick={submit} data-submit>
            {busy ? ot('task.submitting') : ot('task.submit')}
          </button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

export function NewProjectDialog() {
  const { ws, scope } = useShell();
  const router = useRouter();
  const qc = useQueryClient();
  const close = useClose();
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (!name.trim() || busy) return;
    setBusy(true);
    try {
      const p = await createProject(name.trim());
      // U9 A-3: the rail shows the new project at once (the re-read follows)
      qc.setQueryData<ProjectBrief[]>(qk.projects(scope), (old) => (old && !old.some((x) => x.id === p.id) ? [...old, { id: p.id, name: p.name, status: p.status ?? 'active', brief_channel: p.brief_channel ?? null }] : old));
      // U9 A-3: the new channels must be known by name before the screen opens them (never channel-xxxx)
      await Promise.all([qc.invalidateQueries({ queryKey: qk.projects(scope) }), qc.invalidateQueries({ queryKey: qk.discover(scope) })]);
      router.replace(p.brief_channel ? paths.channel(ws, p.brief_channel, p.id) : paths.project(ws, p.id));
    } catch (e) {
      toast.error(`${ot('newProject.failed')}: ${errorText(e)}`);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open onOpenChange={(o) => { if (!o) close(); }}>
      <DialogContent className="oaui oaui-dialog" data-dialog="new-project">
        <DialogTitle>{ot('newProject.title')}</DialogTitle>
        <label className="oaui-field">{ot('newProject.name')}
          <input className="oaui-input" value={name} onChange={(e) => setName(e.target.value)} autoFocus name="project-title" autoComplete="off" data-1p-ignore data-lpignore="true"
            onKeyDown={(e) => { if (e.key === 'Enter' && !e.nativeEvent.isComposing) void submit(); }} />
        </label>
        <p className="oaui-muted">{ot('newProject.hint')}</p>
        <div className="oaui-dialog-foot">
          <button className="oaui-link" onClick={close}>{ot('dialog.cancel')}</button>
          <button className="oaui-btn" disabled={busy || !name.trim()} onClick={submit}>{ot('newProject.create')}</button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** U11-5: a project's icon (an emoji on a colour, or the default) and its short rail label. */
export function ProjectLookDialog({ pid }: { pid: string }) {
  const { scope } = useShell();
  const qc = useQueryClient();
  const close = useClose();
  const side = useSidebar(pid).data?.project;
  const [emoji, setEmoji] = useState<string | null>(null);
  const [color, setColor] = useState<string | null>(null);
  const [label, setLabel] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (!side) return null;
  const e = (emoji ?? side.icon?.emoji ?? '').trim();
  const c = color ?? side.icon?.color ?? PROJECT_COLORS[0];
  const l = label ?? side.label ?? '';
  const save = async () => {
    setBusy(true);
    try {
      await patchProject(pid, { icon: e ? { emoji: e, color: c } : null, label: l.trim() || null });
      await Promise.all([qc.invalidateQueries({ queryKey: qk.projects(scope) }), qc.invalidateQueries({ queryKey: qk.sidebar(scope, pid) }),
        qc.invalidateQueries({ queryKey: qk.overview(scope) })]);
      toast.success(ot('dates.saved'));
      close();
    } catch (err) { toast.error(ot('dialog.failed', { why: errorText(err) })); } finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={(o) => { if (!o) close(); }}>
      <DialogContent className="oaui oaui-dialog" data-dialog="project-look">
        <DialogTitle>{ot('look.title')}</DialogTitle>
        <div className="oaui-look-preview">
          <ProjectIcon name={side.name} icon={e ? { emoji: e, color: c } : null} size={56} />
          <span className="oaui-rlab big">{l.trim() || ot('look.labelDefault')}</span>
        </div>
        <label className="oaui-field">{ot('look.emoji')}
          <input className="oaui-input" value={e} maxLength={16} onChange={(ev) => setEmoji(ev.target.value)} name="project-emoji"
            placeholder={ot('look.emojiHint')} autoComplete="off" data-1p-ignore data-lpignore="true" />
        </label>
        <div className="oaui-field">{ot('look.color')}
          <div className="oaui-swatches" role="radiogroup">
            {PROJECT_COLORS.map((x) => (
              <button key={x} type="button" role="radio" aria-checked={c === x} aria-label={x} className={`oaui-swatch${c === x ? ' on' : ''}`}
                style={{ background: x }} onClick={() => setColor(x)} data-swatch={x} disabled={!e} />
            ))}
          </div>
        </div>
        <label className="oaui-field">{ot('look.label')}
          <input className="oaui-input" value={l} maxLength={MAX_LABEL_LEN} onChange={(ev) => setLabel(ev.target.value)} name="project-label"
            autoComplete="off" data-1p-ignore data-lpignore="true" />
        </label>
        <p className="oaui-muted">{ot('look.hint')}</p>
        <div className="oaui-dialog-foot">
          <button className="oaui-link" onClick={close}>{ot('dialog.cancel')}</button>
          <button className="oaui-btn" disabled={busy} onClick={save} data-submit>{ot('look.save')}</button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
