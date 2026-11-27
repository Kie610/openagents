'use client';

import { useCallback, useState } from 'react';
import { useQueries, useQuery, useQueryClient } from '@tanstack/react-query';
import { discover, getSidebar, listProjects, loadHistory, pollAfter, sidebarChannels, type Sidebar } from '@/lib/oadev-ui/client';
import { qk } from '@/lib/oadev-ui/keys';
import { mergeEvents, type Conversation } from '@/lib/oadev-ui/messages';
import { useFallbackInterval, useShell } from './shell-context';

export function useProjects() {
  const { scope } = useShell();
  return useQuery({ queryKey: qk.projects(scope), queryFn: listProjects });
}

export function useSidebar(projectId: string | undefined) {
  const { scope } = useShell();
  const poll = useFallbackInterval(15_000);
  return useQuery({
    queryKey: qk.sidebar(scope, projectId || ''),
    queryFn: () => getSidebar(projectId as string),
    enabled: !!projectId,
    refetchInterval: poll,
  });
}

/** Every project's sidebar (few projects): tells which channels belong to a project. */
export function useAllSidebars() {
  const { scope } = useShell();
  const projects = useProjects();
  const list = projects.data ?? [];
  const results = useQueries({
    queries: list.map((p) => ({ queryKey: qk.sidebar(scope, p.id), queryFn: () => getSidebar(p.id) })),
  });
  const byChannel = new Map<string, { projectId: string; sidebar: Sidebar }>();
  results.forEach((r, i) => {
    if (!r.data) return;
    for (const ch of sidebarChannels(r.data)) {
      byChannel.set(ch.name, { projectId: list[i].id, sidebar: r.data });
      for (const t of ch.threads) byChannel.set(t.name, { projectId: list[i].id, sidebar: r.data });
    }
  });
  return { projects: list, byChannel, loading: projects.isLoading || results.some((r) => r.isLoading) };
}

export function useDiscover() {
  const { scope } = useShell();
  return useQuery({ queryKey: qk.discover(scope), queryFn: discover, staleTime: 60_000 });
}

/**
 * One conversation: the newest page first, then (on refetch, i.e. polling while
 * the stream is down) only what came after the newest event we hold.
 */
export function useConversation(channel: string) {
  const { scope } = useShell();
  const qc = useQueryClient();
  const key = qk.messages(scope, channel);
  const poll = useFallbackInterval(5_000);
  const query = useQuery<Conversation>({
    queryKey: key,
    queryFn: async () => {
      const prev = qc.getQueryData<Conversation>(key);
      const newest = prev?.events[prev.events.length - 1];
      if (prev && newest) return { ...prev, events: mergeEvents(prev.events, await pollAfter(channel, newest.id)) };
      const page = await loadHistory(channel);
      return { events: mergeEvents([], page.events), hasMore: page.hasMore };
    },
    refetchInterval: poll,
    staleTime: Infinity,
  });
  const [loadingOlder, setLoadingOlder] = useState(false);
  const loadOlder = useCallback(async () => {
    const prev = qc.getQueryData<Conversation>(key);
    const oldest = prev?.events[0];
    if (!prev || !oldest || !prev.hasMore) return;
    setLoadingOlder(true);
    try {
      const page = await loadHistory(channel, oldest.id);
      qc.setQueryData<Conversation>(key, (old) => old ? { events: mergeEvents(old.events, page.events), hasMore: page.hasMore } : old);
    } finally {
      setLoadingOlder(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [qc, channel, scope]);
  return { ...query, loadOlder, loadingOlder };
}
