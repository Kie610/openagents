'use client';

/**
 * The rail (left edge): home, the projects, その他, new project.
 *
 * U11-5: each project is its icon with a short label under it (mock v2.1 .rlab); the fixed items carry labels too.
 * U11-6: the person's own folders of projects, like Discord's server folders. A folded folder is one tile with
 * its projects' icons in miniature; an open one is a tinted group. Right-click (or the context-menu key) on a
 * project or a folder for: new folder, put in a folder, take out, rename, ungroup. Saved per person
 * (personal setting oadev_project_folders), so the same rail follows them to every device.
 * U16-1: drag a project or a folder to reorder; drop a project on a folder's tile to put it in, or between the
 * projects of an open folder; drag it out to take it out. The menu has 上へ／下へ for keyboard users. Same setting.
 */
import Link from 'next/link';
import { useEffect, useLayoutEffect, useRef, useState, type DragEvent, type MouseEvent } from 'react';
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
import { moveOnRail, stepOnRail, type RailDest, type RailDrag } from '@/lib/oadev-ui/u16';
import { useShell } from './shell-context';
import { useInbox, useProjects, useSidebar } from './queries';
import { ProjectIcon } from './project-icon';
import { SignalBadge } from './signal-badge';
import { mergeCells } from '@/lib/oadev-ui/n1';

const HOME_KINDS = new Set(['home', 'inbox', 'cross', 'knowledge', 'knowledgeEntry', 'agents']);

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
  const sigs = useInbox().data?.counts.signals;   // N1: red count / blue dot, one count for every badge
  const { folders, save } = useFolders();
  const [menu, setMenu] = useState<Menu | null>(null);
  const [naming, setNaming] = useState<Naming | null>(null);
  // the menu stays inside the window: for a project near the bottom it opens upwards (found in the U16 browser
  // check: its lower items, 上へ／下へ, fell below the window and could not be pressed)
  const menuRef = useRef<HTMLDivElement>(null);
  const [menuTop, setMenuTop] = useState<number | null>(null);
  useLayoutEffect(() => {
    const el = menuRef.current;
    if (!menu || !el) { setMenuTop(null); return; }
    const h = el.getBoundingClientRect().height;
    setMenuTop(Math.max(8, Math.min(menu.y, window.innerHeight - h - 8)));
  }, [menu]);
  const at = (on: boolean) => `oaui-ric${on ? ' active' : ''}`;
  const inOther = screen.kind === 'other' || (screen.kind === 'conversation' && !screen.projectId);
  const entries = railEntries(ids, folders);
  // U16-1: drag and drop
  const [drag, setDrag] = useState<RailDrag | null>(null);
  const [drop, setDrop] = useState<{ key: string; where: 'before' | 'after' | 'into' } | null>(null);
  const topKeys = entries.map((e) => (e.kind === 'folder' ? `f:${e.folder.id}` : `p:${e.id}`));
  const nextTop = (key: string) => topKeys[topKeys.indexOf(key) + 1] ?? null;
  const startDrag = (d: RailDrag) => (e: DragEvent) => {
    e.stopPropagation();
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', d.kind === 'project' ? d.pid : d.id);
    setDrag(d);
  };
  const endDrag = () => { setDrag(null); setDrop(null); };
  /** where a drop over this element lands; null = not a place for what is being dragged */
  const destFor = (target: { kind: 'top'; key: string } | { kind: 'in-folder'; folder: string; pid: string } | { kind: 'folder-head'; folder: string },
    e: DragEvent): { dest: RailDest; mark: { key: string; where: 'before' | 'after' | 'into' } } | null => {
    if (!drag) return null;
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    const y = (e.clientY - r.top) / Math.max(r.height, 1);
    if (target.kind === 'top') {
      const after = y > 0.5;
      return { dest: { zone: 'top', before: after ? nextTop(target.key) : target.key }, mark: { key: target.key, where: after ? 'after' : 'before' } };
    }
    if (target.kind === 'in-folder') {
      if (drag.kind !== 'project') return null;
      const ps = (folders.folders.find((x) => x.id === target.folder)?.projects ?? []).filter((p) => ids.includes(p));
      const after = y > 0.5;
      const next = ps[ps.indexOf(target.pid) + 1] ?? null;
      return { dest: { zone: 'folder', id: target.folder, before: after ? next : target.pid }, mark: { key: `p:${target.pid}`, where: after ? 'after' : 'before' } };
    }
    // a folder's tile: its top quarter and bottom quarter are before / after the folder; the middle puts a project in
    const key = `f:${target.folder}`;
    if (drag.kind === 'project' && y > 0.25 && y < 0.75) return { dest: { zone: 'folder', id: target.folder, before: null }, mark: { key, where: 'into' } };
    const after = y >= 0.5;
    return { dest: { zone: 'top', before: after ? nextTop(key) : key }, mark: { key, where: after ? 'after' : 'before' } };
  };
  const dropProps = (target: Parameters<typeof destFor>[0]) => ({
    onDragOver: (e: DragEvent) => {
      const d = destFor(target, e);
      if (!d) return;
      e.preventDefault();
      e.stopPropagation();
      e.dataTransfer.dropEffect = 'move';
      if (drop?.key !== d.mark.key || drop.where !== d.mark.where) setDrop(d.mark);
    },
    onDrop: (e: DragEvent) => {
      const d = destFor(target, e);
      e.preventDefault();
      e.stopPropagation();
      if (d && drag) void save(moveOnRail(ids, folders, drag, d.dest));
      endDrag();
    },
  });
  const markOf = (key: string) => (drop?.key === key ? drop.where : undefined);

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

  const project = (p: ProjectBrief, small = false, inFolder?: string) => {
    // the project on screen shows its fresh look at once (an edit in the dialog)
    const look = here && here.id === p.id ? { icon: here.icon ?? p.icon, label: here.label ?? p.label } : p;
    return (
      <div key={p.id} className="oaui-rail-item" data-rail-project={p.id} onContextMenu={(e) => openMenu(e, { kind: 'project', pid: p.id })}
        draggable onDragStart={startDrag({ kind: 'project', pid: p.id })} onDragEnd={endDrag} data-drop={markOf(`p:${p.id}`)}
        data-dragging={drag?.kind === 'project' && drag.pid === p.id ? '' : undefined}
        {...dropProps(inFolder ? { kind: 'in-folder', folder: inFolder, pid: p.id } : { kind: 'top', key: `p:${p.id}` })}>
        <Link href={paths.project(ws, p.id)} className={`${at(screen.projectId === p.id)} oaui-ric-project`} title={p.name} aria-label={p.name}>
          <ProjectIcon name={p.name} icon={look.icon} size={small ? 40 : 48} />
          <SignalBadge cell={sigs?.projects[p.id]} name={`project-${p.id}`} />
        </Link>
        <span className="oaui-rlab" data-rail-label>{railLabel(p.name, look.label)}</span>
      </div>
    );
  };

  const folder = (f: Folder, inside: string[]) => {
    const list = inside.map((id) => byId.get(id)).filter(Boolean) as ProjectBrief[];
    const cell = mergeCells(list.map((p) => sigs?.projects[p.id]));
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
        {f.collapsed && <SignalBadge cell={cell} name={`folder-${f.id}`} />}
      </button>
    );
    return (
      <div key={`f:${f.id}`} className={`oaui-rfolder${f.collapsed ? ' folded' : ' open'}`} data-folder={f.id} data-folded={f.collapsed || undefined}
        data-drop={markOf(`f:${f.id}`)}>
        <div className="oaui-rail-item" draggable onDragStart={startDrag({ kind: 'folder', id: f.id })} onDragEnd={endDrag}
          data-dragging={drag?.kind === 'folder' && drag.id === f.id ? '' : undefined} {...dropProps({ kind: 'folder-head', folder: f.id })}>
          {head}
          <span className="oaui-rlab" data-folder-label>{f.name}</span>
        </div>
        {!f.collapsed && list.map((p) => project(p, true, f.id))}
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
          <SignalBadge cell={sigs?.home} name="inbox" />
        </Link>
        <span className="oaui-rlab">{ot('rail.home')}</span>
      </div>
      <div className="oaui-sep" />
      <div className="oaui-rail-projects" data-rail-dragging={drag ? '' : undefined}
        onDragOver={(e) => { if (drag) { e.preventDefault(); } }}
        onDrop={(e) => { e.preventDefault(); if (drag) void save(moveOnRail(ids, folders, drag, { zone: 'top', before: null })); endDrag(); }}>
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
        <div ref={menuRef} className="oaui-menu" role="menu" style={{ left: menu.x, top: menuTop ?? menu.y }} onMouseDown={(e) => e.stopPropagation()} data-rail-menu={menu.kind}>
          {menu.kind === 'project' ? (
            <>
              <button role="menuitem" onClick={() => { setNaming({ mode: 'create', pid: menu.pid }); setMenu(null); }} data-menu="new-folder">{ot('folder.new')}</button>
              {folders.folders.filter((f) => f !== where).map((f) => (
                <button key={f.id} role="menuitem" onClick={() => { void save(moveIntoFolder(ids, folders, menu.pid, f.id)); setMenu(null); }} data-menu={`into-${f.id}`}>
                  {ot('folder.into', { name: f.name })}
                </button>
              ))}
              {where && <button role="menuitem" onClick={() => { void save(takeOutOfFolder(ids, folders, menu.pid)); setMenu(null); }} data-menu="out">{ot('folder.out', { name: where.name })}</button>}
              <button role="menuitem" onClick={() => { void save(stepOnRail(ids, folders, { kind: 'project', pid: menu.pid }, -1)); setMenu(null); }} data-menu="up">{ot('rail.up')}</button>
              <button role="menuitem" onClick={() => { void save(stepOnRail(ids, folders, { kind: 'project', pid: menu.pid }, 1)); setMenu(null); }} data-menu="down">{ot('rail.down')}</button>
            </>
          ) : (
            <>
              <button role="menuitem" onClick={() => { setNaming({ mode: 'rename', folder: menu.folder }); setMenu(null); }} data-menu="rename">{ot('folder.rename')}</button>
              <button role="menuitem" onClick={() => { void save(toggleFolder(folders, menu.folder.id)); setMenu(null); }} data-menu="toggle">
                {ot(menu.folder.collapsed ? 'folder.expand' : 'folder.collapse')}
              </button>
              <button role="menuitem" onClick={() => { void save(stepOnRail(ids, folders, { kind: 'folder', id: menu.folder.id }, -1)); setMenu(null); }} data-menu="up">{ot('rail.up')}</button>
              <button role="menuitem" onClick={() => { void save(stepOnRail(ids, folders, { kind: 'folder', id: menu.folder.id }, 1)); setMenu(null); }} data-menu="down">{ot('rail.down')}</button>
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
