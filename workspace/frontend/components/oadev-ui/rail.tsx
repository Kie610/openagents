'use client';

/**
 * The rail (left edge): home, the projects, その他, new project.
 *
 * U11-5: each project is its icon with a short label under it (mock v2.1 .rlab); the fixed items carry labels too.
 * U11-6: the person's own folders of projects, like Discord's server folders. A folded folder is one tile with
 * its projects' icons in miniature; an open one is a tinted group. Right-click (or the context-menu key) on a
 * project or a folder for: new folder, put in a folder, take out, rename, ungroup. Saved per person
 * (personal setting oadev_project_folders), so the same rail follows them to every device.
 */
import Link from 'next/link';
import { useEffect, useState, type MouseEvent } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Folder as FolderIcon, Home, MessagesSquare, Plus } from 'lucide-react';
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog';
import { getProjectFolders, putProjectFolders, type ProjectBrief } from '@/lib/oadev-ui/client';
import { ot } from '@/lib/oadev-ui/i18n';
import { qk } from '@/lib/oadev-ui/keys';
import { paths, type Screen } from '@/lib/oadev-ui/routes';
import {
  createFolder, deleteFolder, EMPTY_FOLDERS, moveIntoFolder, railEntries, railLabel, renameFolder, takeOutOfFolder, toggleFolder,
  type Folder, type Folders,
} from '@/lib/oadev-ui/u11';
import { useShell } from './shell-context';
import { useInbox, useProjects, useSidebar } from './queries';
import { ProjectIcon } from './project-icon';

const HOME_KINDS = new Set(['home', 'inbox', 'cross', 'knowledge', 'knowledgeEntry', 'agents']);

function Badge({ n, name }: { n?: number; name: string }) {
  return n ? <span className="oaui-badge" data-badge={name}>{n > 99 ? '99+' : n}</span> : null;
}

type MenuTarget = { kind: 'project'; pid: string } | { kind: 'folder'; folder: Folder };
type Menu = MenuTarget & { x: number; y: number };
type Naming = { mode: 'create'; pid: string } | { mode: 'rename'; folder: Folder };

// saves go one at a time and each sends the newest state, so quick edits (create, put in, fold) can't
// arrive out of order and leave an older state stored (found in the browser check)
let saving: Promise<void> = Promise.resolve();

function useFolders() {
  const { scope } = useShell();
  const qc = useQueryClient();
  const key = qk.settings(scope, 'project-folders');
  const q = useQuery({ queryKey: key, queryFn: getProjectFolders, staleTime: 60_000 });
  const save = (next: Folders) => {
    const before = qc.getQueryData<Folders>(key);
    qc.setQueryData(key, next);   // the rail changes at once; a failed save puts it back
    saving = saving.then(async () => {
      try { await putProjectFolders(qc.getQueryData<Folders>(key) ?? next); } catch {
        qc.setQueryData(key, before);
        toast.error(ot('folder.saveFailed'));
      }
    });
    return saving;
  };
  return { folders: q.data ?? EMPTY_FOLDERS, save };
}

export function Rail({ screen }: { screen: Screen }) {
  const { ws } = screen;
  const projects = useProjects();
  // U9 A-1: the project on screen follows its own fresh state at once (closing it drops it; the list re-read confirms it)
  const here = useSidebar(screen.projectId).data?.project;
  const shown = (projects.data ?? []).filter((p) => (here && here.id === p.id ? here.status : p.status) === 'active');
  const byId = new Map(shown.map((p) => [p.id, p]));
  const ids = shown.map((p) => p.id);
  const counts = useInbox().data?.counts;
  const { folders, save } = useFolders();
  const [menu, setMenu] = useState<Menu | null>(null);
  const [naming, setNaming] = useState<Naming | null>(null);
  const at = (on: boolean) => `oaui-ric${on ? ' active' : ''}`;
  const inOther = screen.kind === 'other' || (screen.kind === 'conversation' && !screen.projectId);
  const entries = railEntries(ids, folders);

  useEffect(() => {
    if (!menu) return;
    const off = () => setMenu(null);
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') off(); };
    window.addEventListener('mousedown', off);
    window.addEventListener('keydown', key);
    window.addEventListener('resize', off);
    return () => { window.removeEventListener('mousedown', off); window.removeEventListener('keydown', key); window.removeEventListener('resize', off); };
  }, [menu]);

  const openMenu = (e: MouseEvent, m: MenuTarget) => {
    e.preventDefault();
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    setMenu({ ...m, x: r.right + 6, y: r.top });
  };

  const project = (p: ProjectBrief, small = false) => {
    // the project on screen shows its fresh look at once (an edit in the dialog)
    const look = here && here.id === p.id ? { icon: here.icon ?? p.icon, label: here.label ?? p.label } : p;
    return (
      <div key={p.id} className="oaui-rail-item" data-rail-project={p.id} onContextMenu={(e) => openMenu(e, { kind: 'project', pid: p.id })}>
        <Link href={paths.project(ws, p.id)} className={`${at(screen.projectId === p.id)} oaui-ric-project`} title={p.name} aria-label={p.name}>
          <ProjectIcon name={p.name} icon={look.icon} size={small ? 40 : 48} />
          <Badge n={counts?.by_project[p.id]} name={`project-${p.id}`} />
        </Link>
        <span className="oaui-rlab" data-rail-label>{railLabel(p.name, look.label)}</span>
      </div>
    );
  };

  const folder = (f: Folder, inside: string[]) => {
    const list = inside.map((id) => byId.get(id)).filter(Boolean) as ProjectBrief[];
    const unread = list.reduce((s, p) => s + (counts?.by_project[p.id] ?? 0), 0);
    const holdsCurrent = list.some((p) => p.id === screen.projectId);
    const head = (
      <button type="button" className={`oaui-rfolder-tile${f.collapsed && holdsCurrent ? ' holds' : ''}`} title={f.name}
        aria-label={ot(f.collapsed ? 'folder.open' : 'folder.close', { name: f.name })} aria-expanded={!f.collapsed}
        onClick={() => void save(toggleFolder(folders, f.id))} onContextMenu={(e) => openMenu(e, { kind: 'folder', folder: f })} data-folder-toggle={f.id}>
        {f.collapsed && list.length > 0 ? (
          <span className="oaui-rfolder-grid">
            {list.slice(0, 4).map((p) => <ProjectIcon key={p.id} name={p.name} icon={p.icon} size={18} />)}
          </span>
        ) : <FolderIcon size={20} />}
        {f.collapsed && <Badge n={unread} name={`folder-${f.id}`} />}
      </button>
    );
    return (
      <div key={`f:${f.id}`} className={`oaui-rfolder${f.collapsed ? ' folded' : ' open'}`} data-folder={f.id} data-folded={f.collapsed || undefined}>
        <div className="oaui-rail-item">
          {head}
          <span className="oaui-rlab" data-folder-label>{f.name}</span>
        </div>
        {!f.collapsed && list.map((p) => project(p, true))}
      </div>
    );
  };

  const where = menu?.kind === 'project' ? folders.folders.find((f) => f.projects.includes(menu.pid)) : undefined;
  return (
    <nav className="oaui-rail" aria-label={ot('rail.projects')}>
      {/* home v2: home is the way in to the inbox too; its badge is the inbox count (one source) */}
      <div className="oaui-rail-item">
        <Link href={paths.home(ws)} className={at(HOME_KINDS.has(screen.kind))} title={ot('rail.home')} aria-label={ot('rail.home')} data-rail-home>
          <Home size={20} />
          <Badge n={counts?.total} name="inbox" />
        </Link>
        <span className="oaui-rlab">{ot('rail.home')}</span>
      </div>
      <div className="oaui-sep" />
      <div className="oaui-rail-projects">
        {entries.map((e) => (e.kind === 'folder' ? folder(e.folder, e.projects) : byId.get(e.id) ? project(byId.get(e.id)!) : null))}
      </div>
      <div className="oaui-spacer" />
      <div className="oaui-rail-item">
        <Link href={paths.other(ws)} className={at(inOther)} title={ot('rail.other')} aria-label={ot('rail.other')}>
          <MessagesSquare size={20} />
        </Link>
        <span className="oaui-rlab">{ot('rail.other')}</span>
      </div>
      {/* new project: always last, same place on every screen (cross-screen rule) */}
      <div className="oaui-rail-item">
        <Link href="?new=project" className="oaui-ric oaui-ric-new" title={ot('rail.new')} aria-label={ot('rail.new')} scroll={false}>
          <Plus size={20} />
        </Link>
        <span className="oaui-rlab">{ot('rail.newShort')}</span>
      </div>

      {menu && (
        <div className="oaui-menu" role="menu" style={{ left: menu.x, top: menu.y }} onMouseDown={(e) => e.stopPropagation()} data-rail-menu={menu.kind}>
          {menu.kind === 'project' ? (
            <>
              <button role="menuitem" onClick={() => { setNaming({ mode: 'create', pid: menu.pid }); setMenu(null); }} data-menu="new-folder">{ot('folder.new')}</button>
              {folders.folders.filter((f) => f !== where).map((f) => (
                <button key={f.id} role="menuitem" onClick={() => { void save(moveIntoFolder(ids, folders, menu.pid, f.id)); setMenu(null); }} data-menu={`into-${f.id}`}>
                  {ot('folder.into', { name: f.name })}
                </button>
              ))}
              {where && <button role="menuitem" onClick={() => { void save(takeOutOfFolder(ids, folders, menu.pid)); setMenu(null); }} data-menu="out">{ot('folder.out', { name: where.name })}</button>}
            </>
          ) : (
            <>
              <button role="menuitem" onClick={() => { setNaming({ mode: 'rename', folder: menu.folder }); setMenu(null); }} data-menu="rename">{ot('folder.rename')}</button>
              <button role="menuitem" onClick={() => { void save(toggleFolder(folders, menu.folder.id)); setMenu(null); }} data-menu="toggle">
                {ot(menu.folder.collapsed ? 'folder.expand' : 'folder.collapse')}
              </button>
              <button role="menuitem" className="danger" onClick={() => { void save(deleteFolder(ids, folders, menu.folder.id)); setMenu(null); }} data-menu="ungroup">{ot('folder.ungroup')}</button>
            </>
          )}
        </div>
      )}
      {naming && (
        <FolderNameDialog initial={naming.mode === 'rename' ? naming.folder.name : ''} title={ot(naming.mode === 'rename' ? 'folder.rename' : 'folder.new')}
          onClose={() => setNaming(null)}
          onSubmit={(name) => {
            void save(naming.mode === 'rename' ? renameFolder(folders, naming.folder.id, name)
              : createFolder(ids, folders, name, naming.pid, `f${Date.now().toString(36)}`));
            setNaming(null);
          }} />
      )}
    </nav>
  );
}

function FolderNameDialog({ initial, title, onClose, onSubmit }: { initial: string; title: string; onClose: () => void; onSubmit: (name: string) => void }) {
  const [name, setName] = useState(initial);
  const ok = name.trim().length > 0 && name.trim().length <= 40;
  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className="oaui oaui-dialog" data-dialog="folder-name">
        <DialogTitle>{title}</DialogTitle>
        <label className="oaui-field">{ot('folder.name')}
          <input className="oaui-input" value={name} maxLength={40} autoFocus onChange={(e) => setName(e.target.value)} name="folder-name"
            autoComplete="off" data-1p-ignore data-lpignore="true"
            onKeyDown={(e) => { if (e.key === 'Enter' && !e.nativeEvent.isComposing && ok) onSubmit(name); }} />
        </label>
        <p className="oaui-muted">{ot('folder.hint')}</p>
        <div className="oaui-dialog-foot">
          <button className="oaui-link" onClick={onClose}>{ot('dialog.cancel')}</button>
          <button className="oaui-btn" disabled={!ok} onClick={() => onSubmit(name)} data-submit>{ot('folder.save')}</button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
