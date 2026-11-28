'use client';

/**
 * Setting a project up (E2E from project creation, 2026-11-27): a new channel
 * (?new=channel), a new category (?new=category) and arranging channels into
 * categories (?new=arrange). Opened from the project's second column by people
 * who can edit the project; the API answers 403 for anyone else.
 */
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog';
import {
  createCategory, createProjectChannel, deleteCategory, moveChannel, renameCategory, sidebarChannels,
} from '@/lib/oadev-ui/client';
import { ot } from '@/lib/oadev-ui/i18n';
import { qk } from '@/lib/oadev-ui/keys';
import { paths } from '@/lib/oadev-ui/routes';
import { useShell } from './shell-context';
import { ChannelName } from './skel';
import { useSidebar } from './queries';
import { errorText } from './task-actions';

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

function useRefresh(pid: string) {
  const { scope } = useShell();
  const qc = useQueryClient();
  return () => { void qc.invalidateQueries({ queryKey: qk.project(scope, pid) }); void qc.invalidateQueries({ queryKey: qk.discover(scope) }); };
}

export function NewChannelDialog({ pid }: { pid: string }) {
  const { ws } = useShell();
  const router = useRouter();
  const close = useClose();
  const refresh = useRefresh(pid);
  const cats = useSidebar(pid).data?.categories ?? [];
  const [title, setTitle] = useState('');
  const [cat, setCat] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (!title.trim() || busy) return;
    setBusy(true);
    try {
      const r = await createProjectChannel(pid, { title: title.trim(), category_id: cat || undefined });
      refresh();
      router.push(paths.channel(ws, r.channel.name, pid));
    } catch (e) { toast.error(ot('dialog.failed', { why: errorText(e) })); } finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={(o) => { if (!o) close(); }}>
      <DialogContent className="oaui oaui-dialog" data-dialog="new-channel">
        <DialogTitle>{ot('setup.newChannel')}</DialogTitle>
        <label className="oaui-field">{ot('setup.channelTitle')}
          <input className="oaui-input" value={title} onChange={(e) => setTitle(e.target.value)} name="title" autoFocus
            onKeyDown={(e) => { if (e.key === 'Enter') void submit(); }} />
        </label>
        <label className="oaui-field">{ot('setup.category')}
          <select className="oaui-select" value={cat} onChange={(e) => setCat(e.target.value)} name="category">
            <option value="">{ot('col2.uncategorized')}</option>
            {cats.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </label>
        <div className="oaui-dialog-foot">
          <button className="oaui-link" onClick={close}>{ot('dialog.cancel')}</button>
          <button className="oaui-btn" disabled={busy || !title.trim()} onClick={submit} data-submit>{ot('docs.create')}</button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

export function NewCategoryDialog({ pid }: { pid: string }) {
  const close = useClose();
  const refresh = useRefresh(pid);
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (!name.trim() || busy) return;
    setBusy(true);
    try { await createCategory(pid, name.trim()); refresh(); close(); }
    catch (e) { toast.error(ot('dialog.failed', { why: errorText(e) })); } finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={(o) => { if (!o) close(); }}>
      <DialogContent className="oaui oaui-dialog" data-dialog="new-category">
        <DialogTitle>{ot('setup.newCategory')}</DialogTitle>
        <label className="oaui-field">{ot('setup.categoryName')}
          <input className="oaui-input" value={name} onChange={(e) => setName(e.target.value)} name="name" autoComplete="off" data-1p-ignore data-lpignore="true" autoFocus
            onKeyDown={(e) => { if (e.key === 'Enter') void submit(); }} />
        </label>
        <div className="oaui-dialog-foot">
          <button className="oaui-link" onClick={close}>{ot('dialog.cancel')}</button>
          <button className="oaui-btn" disabled={busy || !name.trim()} onClick={submit} data-submit>{ot('docs.create')}</button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** Each channel with a category select (moves at once); categories can be renamed or removed here. */
export function ArrangeDialog({ pid }: { pid: string }) {
  const close = useClose();
  const refresh = useRefresh(pid);
  const side = useSidebar(pid).data;
  const [busy, setBusy] = useState(false);
  if (!side) return null;
  const where = new Map<string, string>();
  for (const c of side.categories) for (const ch of c.channels) where.set(ch.id, c.id);
  const pinned = new Set((side.pinned ?? []).map((c) => c.id));
  const channels = sidebarChannels(side).filter((c) => !pinned.has(c.id));   // U18: the fixed section is not arranged
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    try { await fn(); refresh(); } catch (e) { toast.error(ot('dialog.failed', { why: errorText(e) })); } finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={(o) => { if (!o) close(); }}>
      <DialogContent className="oaui oaui-dialog oaui-dialog-wide" data-dialog="arrange">
        <DialogTitle>{ot('setup.arrange')}</DialogTitle>
        <h3 className="oaui-cat">{ot('setup.categories')}</h3>
        {side.categories.length === 0 ? <p className="oaui-muted">{ot('setup.noCategories')}</p> : (
          <ul className="oaui-arrange">
            {side.categories.map((c) => (
              <li key={c.id} data-arrange-category={c.name}>
                <span>{c.name}</span>
                <button className="oaui-link" disabled={busy} onClick={() => {
                  const n = window.prompt(ot('setup.rename'), c.name);
                  if (n && n.trim() && n.trim() !== c.name) void run(() => renameCategory(pid, c.id, n.trim()));
                }}>{ot('setup.renameShort')}</button>
                <button className="oaui-link danger" disabled={busy} onClick={() => {
                  if (window.confirm(ot('setup.deleteCategory', { name: c.name }))) void run(() => deleteCategory(pid, c.id));
                }}>{ot('team.remove')}</button>
              </li>
            ))}
          </ul>
        )}
        <h3 className="oaui-cat">{ot('setup.channels')}</h3>
        <table className="oaui-table">
          <tbody>
            {channels.map((ch) => (
              <tr key={ch.id} data-arrange-channel={ch.title || ch.name}>
                <td># <ChannelName ch={ch} /></td>
                <td>
                  <select className="oaui-select" value={where.get(ch.id) ?? ''} disabled={busy} name={`cat-${ch.id}`}
                    onChange={(e) => { const v = e.target.value || null; void run(() => moveChannel(pid, ch.id, v)); }}>
                    <option value="">{ot('col2.uncategorized')}</option>
                    {side.categories.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                  </select>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="oaui-dialog-foot"><button className="oaui-btn" onClick={close} data-submit>{ot('setup.close')}</button></div>
      </DialogContent>
    </Dialog>
  );
}
