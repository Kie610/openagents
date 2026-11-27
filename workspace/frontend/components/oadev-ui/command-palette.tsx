'use client';

/** Ctrl+K: jump by name to a screen, a project or a channel (client-side name match). */
import { useMemo, useState } from 'react';
import { useRouter } from 'next/navigation';
import { Command, CommandDialog, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from '@/components/ui/command';
import { ot } from '@/lib/oadev-ui/i18n';
import { paths, SECTIONS } from '@/lib/oadev-ui/routes';
import { searchItems, type SearchItem } from '@/lib/oadev-ui/search';
import { sidebarChannels } from '@/lib/oadev-ui/client';
import { useShell } from './shell-context';
import { useAllSidebars, useDiscover } from './queries';

const SECTION_LABEL = { tasks: 'screen.tasks', issues: 'screen.issues', docs: 'screen.docs', team: 'screen.team', workflows: 'screen.workflows' } as const;

export function CommandPalette({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const { ws } = useShell();
  const router = useRouter();
  const [q, setQ] = useState('');
  const disc = useDiscover();
  const { projects, byChannel } = useAllSidebars();

  const items = useMemo<SearchItem[]>(() => {
    const out: SearchItem[] = [
      { id: 's:home', group: 'screens', label: ot('screen.home'), href: paths.home(ws) },
      { id: 's:inbox', group: 'screens', label: ot('screen.inbox'), href: paths.inbox(ws) },
      { id: 's:other', group: 'screens', label: ot('screen.other'), href: paths.other(ws) },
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
      out.push({ id: `c:${name}`, group: 'channels', label: ch?.title || name, hint: `${where.sidebar.project.name} ${name}`, href: paths.channel(ws, name, where.projectId) });
    }
    for (const c of disc.data?.channels ?? []) {
      const name = c.address.replace(/^channel\//, '');
      if (seen.has(name) || c.status === 'deleted') continue;
      out.push({ id: `c:${name}`, group: 'channels', label: c.title || name, hint: name, href: paths.channel(ws, name) });
    }
    return out;
  }, [ws, projects, byChannel, disc.data]);

  const hits = searchItems(items, q);
  const groups = (['screens', 'projects', 'channels'] as const).map((g) => ({ g, list: hits.filter((h) => h.group === g) }));

  return (
    <CommandDialog open={open} onOpenChange={(o) => { onOpenChange(o); if (!o) setQ(''); }} title={ot('search.open')} description={ot('search.placeholder')}>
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
        </CommandList>
      </Command>
    </CommandDialog>
  );
}
