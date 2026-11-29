'use client';

/**
 * The new shell: rail 72 / second column 240 (fixed inside a project) /
 * center / right panel 240. Under 1280px the right panel is an overlay;
 * under 760px the rail and the second column move into a left drawer.
 */
import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { usePathname, useSearchParams } from 'next/navigation';
import Link from 'next/link';
import { Keyboard, Menu, PanelRight, Search, Settings } from 'lucide-react';
import { Sheet, SheetContent, SheetTitle } from '@/components/ui/sheet';
import { ot } from '@/lib/oadev-ui/i18n';
import { hasPanel, layoutMode, loadPanelMemory, panelDocked, savePanelMemory, type PanelMemory } from '@/lib/oadev-ui/panel';
import { parseScreen, paths, type Screen } from '@/lib/oadev-ui/routes';
import { Rail } from './rail';
import { SecondColumn } from './second-column';
import { RightPanel } from './right-panel';
import { CommandPalette } from './command-palette';
import { ConnectionBar } from './connection-bar';
import { ShortcutsDialog, useGlobalKeys } from './keyboard';
import { NewProjectDialog, NewTaskDialog, ProjectLookDialog } from './new-dialogs';
import { DecomposeDialog, ReassignDialog } from './task-dialogs';
import { ReposDialog } from './issues';
import { ArrangeDialog, NewCategoryDialog, NewChannelDialog } from './channel-dialogs';

function useWidth(): number {
  const [w, setW] = useState(() => (typeof window === 'undefined' ? 1440 : window.innerWidth));
  useEffect(() => {
    const on = () => setW(window.innerWidth);
    window.addEventListener('resize', on);
    return () => window.removeEventListener('resize', on);
  }, []);
  return w;
}

export function Shell({ ws, children }: { ws: string; children: ReactNode }) {
  const pathname = usePathname() || '';
  const screen: Screen = parseScreen(pathname) ?? { kind: 'unknown', ws };
  const params = useSearchParams();
  const selected = !!params.get('sel');
  const creating = params.get('new');
  const width = useWidth();
  const mode = layoutMode(width);
  const [memory, setMemory] = useState<PanelMemory>({});
  useEffect(() => { setMemory(loadPanelMemory(window.localStorage)); }, []);
  const docked = panelDocked(screen.kind, width, memory, selected);
  const [overlay, setOverlay] = useState(false);
  const [drawer, setDrawer] = useState(false);
  const [search, setSearch] = useState(false);
  // U12-3: Ctrl/⌘+B hides the navigation column (remembered), ? lists the shortcuts
  const [navHidden, setNavHidden] = useState(false);
  useEffect(() => { setNavHidden(window.localStorage.getItem('oaui.navHidden') === '1'); }, []);
  const [shortcuts, setShortcuts] = useState(false);
  const toggleNav = useCallback(() => {
    if (window.innerWidth < 760) { setDrawer((d) => !d); return; }
    setNavHidden((h) => { window.localStorage.setItem('oaui.navHidden', h ? '0' : '1'); return !h; });
  }, []);
  const openShortcuts = useCallback(() => setShortcuts(true), []);
  useGlobalKeys({ toggleNav, openShortcuts });
  useEffect(() => {
    const on = () => setShortcuts(true);
    window.addEventListener('oaui:shortcuts', on);
    return () => window.removeEventListener('oaui:shortcuts', on);
  }, []);

  // a new screen closes the overlays
  useEffect(() => { setOverlay(false); setDrawer(false); }, [pathname]);
  // on a medium-width board, selecting a card opens its panel as an overlay
  useEffect(() => { if (selected && mode !== 'wide') setOverlay(true); }, [selected, params, mode]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); setSearch((s) => !s); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const togglePanel = useCallback(() => {
    if (mode !== 'wide') { setOverlay((o) => !o); return; }
    const next = { ...memory, [screen.kind]: !docked };
    setMemory(next);
    savePanelMemory(window.localStorage, next);
  }, [mode, memory, screen.kind, docked]);

  const panelAvailable = hasPanel(screen.kind, selected);

  // settings use the whole screen (plan §6 exception): no rail, second column or right panel
  if (screen.kind === 'settings') {
    return (
      <div className={`oaui oaui-root oaui-${mode} oaui-settings-root`}>
        <ConnectionBar />
        {children}
        <CommandPalette open={search} onOpenChange={setSearch} />
        {shortcuts && <ShortcutsDialog onClose={() => setShortcuts(false)} />}
      </div>
    );
  }
  const here = `${pathname}${params.toString() ? `?${params}` : ''}`;

  return (
    <div className={`oaui oaui-root oaui-${mode}`}>
      <header className="oaui-top">
        {mode === 'narrow' && (
          <button className="oaui-icon" aria-label={ot('drawer.menu')} onClick={() => setDrawer(true)}><Menu size={18} /></button>
        )}
        <button className="oaui-search" onClick={() => setSearch(true)}>
          <Search size={14} /><span>{ot('search.open')}</span><kbd>Ctrl K</kbd>
        </button>
        <div className="oaui-top-right">
          <button className="oaui-icon" onClick={() => setShortcuts(true)} aria-label={ot('keys.title')} title={`${ot('keys.title')} (?)`} data-open-shortcuts>
            <Keyboard size={17} />
          </button>
          <Link className="oaui-icon" href={paths.settings(ws, 'templates', { from: here })} aria-label={ot('settings.title')} title={ot('settings.title')} data-open-settings>
            <Settings size={17} />
          </Link>
          {/* always in the same place; disabled where the screen has nothing for the right */}
          <button className={`oaui-icon${docked || overlay ? ' on' : ''}`} aria-label={ot('panel.toggle')} aria-pressed={docked || overlay}
            onClick={togglePanel} disabled={!panelAvailable}>
            <PanelRight size={18} />
          </button>
        </div>
      </header>
      <ConnectionBar />
      <div className={`oaui-body${docked ? ' with-panel' : ''}${navHidden ? ' nav-hidden' : ''}`}>
        {mode !== 'narrow' && <Rail screen={screen} />}
        {mode !== 'narrow' && !navHidden && <SecondColumn screen={screen} />}
        <main className="oaui-center">{children}</main>
        {docked && <aside className="oaui-panel"><RightPanel screen={screen} /></aside>}
      </div>

      {mode === 'narrow' && (
        <Sheet open={drawer} onOpenChange={setDrawer}>
          <SheetContent side="left" className="oaui oaui-drawer-left">
            <SheetTitle className="sr-only">{ot('drawer.menu')}</SheetTitle>
            <div className="oaui-drawer-cols"><Rail screen={screen} /><SecondColumn screen={screen} /></div>
          </SheetContent>
        </Sheet>
      )}
      {!docked && panelAvailable && (
        <Sheet open={overlay} onOpenChange={setOverlay}>
          <SheetContent side="right" className="oaui oaui-drawer-right">
            <SheetTitle className="sr-only">{ot('panel.toggle')}</SheetTitle>
            <RightPanel screen={screen} />
          </SheetContent>
        </Sheet>
      )}
      <CommandPalette open={search} onOpenChange={setSearch} />
      {shortcuts && <ShortcutsDialog onClose={() => setShortcuts(false)} />}
      {creating === 'project' && <NewProjectDialog />}
      {creating === 'project-look' && screen.projectId && <ProjectLookDialog pid={screen.projectId} />}
      {creating === 'task' && screen.projectId && <NewTaskDialog pid={screen.projectId} />}
      {creating === 'decompose' && screen.projectId && (screen.taskId || params.get('sel')) && (
        <DecomposeDialog pid={screen.projectId} tid={(screen.taskId || params.get('sel')) as string} />
      )}
      {creating === 'reassign' && screen.projectId && (screen.taskId || params.get('sel')) && (
        <ReassignDialog pid={screen.projectId} tid={(screen.taskId || params.get('sel')) as string} />
      )}
      {creating === 'repos' && screen.projectId && <ReposDialog pid={screen.projectId} />}
      {creating === 'channel' && screen.projectId && <NewChannelDialog pid={screen.projectId} />}
      {creating === 'category' && screen.projectId && <NewCategoryDialog pid={screen.projectId} />}
      {creating === 'arrange' && screen.projectId && <ArrangeDialog pid={screen.projectId} />}
    </div>
  );
}
