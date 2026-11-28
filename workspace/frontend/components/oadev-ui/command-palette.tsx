'use client';

/** Ctrl+K: jump by name to a screen, a project or a channel (client-side name match). */
import { useEffect, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { unifiedSearch } from '@/lib/oadev-ui/client';
import { qk } from '@/lib/oadev-ui/keys';
import { hitHref, KindTag } from './docs';
import { useRouter } from 'next/navigation';
import { Command, CommandDialog, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from '@/components/ui/command';
import { ot } from '@/lib/oadev-ui/i18n';
import { parseScreen, paths, SECTIONS } from '@/lib/oadev-ui/routes';
import { channelName } from '@/lib/oadev-ui/u9';
import { usePathname } from 'next/navigation';
import { searchItems, type SearchItem } from '@/lib/oadev-ui/search';
import { sidebarChannels } from '@/lib/oadev-ui/client';
import { useShell } from './shell-context';
import { useAllSidebars, useDiscover } from './queries';

const SECTION_LABEL = { tasks: 'screen.tasks', issues: 'screen.issues', docs: 'screen.docs', team: 'screen.team', workflows: 'screen.workflows', retro: 'screen.retro' } as const;

export function CommandPalette({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const { ws, scope } = useShell();
  const router = useRouter();
  const here = parseScreen(usePathname() || '');
  const [q, setQ] = useState('');
  const [debounced, setDebounced] = useState('');
  useEffect(() => { const t = setTimeout(() => setDebounced(q.trim()), 250); return () => clearTimeout(t); }, [q]);
  const pid = here?.projectId;
  const found = useQuery({ queryKey: qk.search(scope, debounced, pid ?? '', 'doc,knowledge'), enabled: open && debounced.length >= 2,
    queryFn: () => unifiedSearch(debounced, { project: pid, limit: 10 }), staleTime: 10_000 });
  const disc = useDiscover();
  const { projects, byChannel } = useAllSidebars(open);   // only while the palette is open

  const items = useMemo<SearchItem[]>(() => {
    const out: SearchItem[] = [
      { id: 's:home', group: 'screens', label: ot('screen.home'), href: paths.home(ws) },
      { id: 's:inbox', group: 'screens', label: ot('screen.inbox'), href: paths.inbox(ws) },
      { id: 's:other', group: 'screens', label: ot('screen.other'), href: paths.other(ws) },
      { id: 's:cross', group: 'screens', label: ot('screen.cross'), href: paths.cross(ws) },
      { id: 's:knowledge', group: 'screens', label: ot('screen.knowledge'), href: paths.knowledge(ws) },
      { id: 's:agents', group: 'screens', label: ot('screen.agents'), href: paths.agents(ws) },
    ];
    for (const p of projects) {
      out.push({ id: `p:${p.id}`, group: 'projects', label: p.name, href: paths.project(ws, p.id) });
      for (const s of SECTIONS) out.push({ id: `s:${p.id}:${s}`, group: 'screens', label: `${p.name} ${ot(SECTION_LABEL[s])}`, href: paths.section(ws, p.id, s) });
    }
    const seen = new Set<string>();
    for (const [name, where] of byChannel) {
      const ch = sidebarChannels(where.sidebar).find((c) => c.name === name)
        ?? sidebarChannels(where.sidebar).flatMap((c) => c.threads).find((t) => t.name === name);
      seen.add(name);
      out.push({ id: `c:${name}`, group: 'channels', label: channelName(ch ?? { name }) ?? ot('chan.untitled'), hint: where.sidebar.project.name, href: paths.channel(ws, name, where.projectId) });
    }
    for (const c of disc.data?.channels ?? []) {
      const name = c.address.replace(/^channel\//, '');
      if (seen.has(name) || c.status === 'deleted') continue;
      out.push({ id: `c:${name}`, group: 'channels', label: channelName({ title: c.title, name }) ?? ot('chan.untitled'), hint: undefined, href: paths.channel(ws, name) });
    }
    return out;
  }, [ws, projects, byChannel, disc.data]);

  const hits = searchItems(items, q);
  const groups = (['screens', 'projects', 'channels'] as const).map((g) => ({ g, list: hits.filter((h) => h.group === g) }));

  return (
    <CommandDialog className="oaui-palette" open={open} onOpenChange={(o) => { onOpenChange(o); if (!o) setQ(''); }} title={ot('search.open')} description={ot('search.placeholder')}>
      {/* the list is already filtered by searchItems */}
      <Command shouldFilter={false} className="oaui-cmdk">
        <CommandInput value={q} onValueChange={setQ} placeholder={ot('search.placeholder')} />
        <CommandList>
          <CommandEmpty>{ot('search.empty')}</CommandEmpty>
          {groups.filter((x) => x.list.length > 0).map(({ g, list }) => (
            <CommandGroup key={g} heading={ot(`search.group.${g}`)}>
              {list.map((h) => (
                <CommandItem key={h.id} value={h.id} onSelect={() => { onOpenChange(false); setQ(''); router.push(h.href); }}>
                  <span className="oaui-ellipsis">{h.label}</span>
                  {h.hint && <span className="oaui-hint">{h.hint}</span>}
                </CommandItem>
              ))}
            </CommandGroup>
          ))}
          {debounced.length >= 2 && (found.data?.hits ?? []).length > 0 && (
            <CommandGroup heading={ot('search.group.content')} data-search-content>
              {(found.data?.hits ?? []).map((h) => {
                const href = hitHref(ws, h, pid);
                return (
                  <CommandItem key={`${h.kind}:${h.id}`} value={`${h.kind}:${h.id}`} disabled={!href} data-hit={h.kind}
                    onSelect={() => { if (!href) return; onOpenChange(false); setQ(''); router.push(href); }}>
                    <KindTag kind={h.kind} />
                    <span className="oaui-ellipsis">{h.title}</span>
                    <span className="oaui-hint">{h.kind === 'doc' ? (h.shared ? ot('docs.shared') : h.where) : h.where}</span>
                  </CommandItem>
                );
              })}
            </CommandGroup>
          )}
          <CommandGroup heading={ot('keys.group')}>
            <CommandItem value="keyboard-shortcuts" onSelect={() => { onOpenChange(false); window.dispatchEvent(new Event('oaui:shortcuts')); }} data-palette-shortcuts>
              {ot('keys.title')}
            </CommandItem>
          </CommandGroup>
        </CommandList>
      </Command>
    </CommandDialog>
  );
}
