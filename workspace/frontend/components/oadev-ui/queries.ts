'use client';

import { useCallback, useMemo, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  channelIndex, deliverables, discover, getApproval, getHomeSummary, getInbox, getDecomposition, getProject, getSidebar, getTask, listProjects, listTasks,
  loadHistory, pollAfter, routingOf, taskAudit,
} from '@/lib/oadev-ui/client';
import { qk } from '@/lib/oadev-ui/keys';
import { workspaceApi } from '@/lib/api';
import { mergeEvents, type Conversation } from '@/lib/oadev-ui/messages';
import { addLive, addNewer, addOlder, aroundWindow, AROUND, CHUNK, FIRST, isAtHead } from '@/lib/oadev-ui/u24';
import { useFallbackInterval, useShell } from './shell-context';

/** U14-2: the workspace's people (email → display name), for mentions. Token-only sessions may not read it: empty. */
export function useTeamNames() {
  const { scope } = useShell();
  return useQuery({
    queryKey: [...qk.all(scope), 'team'],
    queryFn: async () => {
      const team = await workspaceApi.getTeam().catch(() => []);
      return Object.fromEntries(team.filter((m) => m.email).map((m) => [m.email.toLowerCase(), (m.displayName || '').trim() || m.email]));
    },
    staleTime: 5 * 60_000,
  });
}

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
/**
 * Every project's sidebar (to know which channels belong to which project). One request per project, so it is
 * read only where it is needed (2026-11-29: the command palette, mounted on every screen, read them all on every
 * page; with ~250 projects that held the inbox and every save behind a queue for a minute and more).
 */
/**
 * Which project each channel (and thread) belongs to, and its name — one request for the whole workspace
 * (speed-up, Kie 2026-11-30). It used to read every project's sidebar, one request per project, which on a
 * workspace with hundreds of closed projects held up everything else the screen asked for (Ctrl+K's search).
 */
export type ChannelPlace = { projectId: string; projectName: string; channel: { name: string; title: string | null } };
export function useChannelIndex(enabled = true) {
  const { scope } = useShell();
  const idx = useQuery({ queryKey: qk.channelIndex(scope), queryFn: channelIndex, enabled, staleTime: 30_000 });
  const byChannel = useMemo(() => {
    const m = new Map<string, ChannelPlace>();
    for (const p of idx.data ?? []) {
      for (const ch of p.channels) {
        m.set(ch.name, { projectId: p.id, projectName: p.name, channel: ch });
        for (const t of ch.threads) m.set(t.name, { projectId: p.id, projectName: p.name, channel: t });
      }
    }
    return m;
  }, [idx.data]);
  return { byChannel, loading: idx.isLoading };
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
      if (prev && !isAtHead(prev)) return prev;   // U24: away from the head — live posts come as a count (SSE)
      if (prev && newest) return addLive(prev, await pollAfter(channel, newest.id));
      const page = await loadHistory(channel, undefined, FIRST);
      return { events: mergeEvents([], page.events), hasMore: page.hasMore, atHead: true };
    },
    refetchInterval: poll,
    staleTime: Infinity,
  });
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [loadingNewer, setLoadingNewer] = useState(false);
  const busy = useRef(false);
  /** U24: the next CHUNK older posts (P2: past KEEP the newest end is dropped) */
  const loadOlder = useCallback(async () => {
    const prev = qc.getQueryData<Conversation>(key);
    const oldest = prev?.events[0];
    if (!prev || !oldest || !prev.hasMore || busy.current) return;
    busy.current = true;
    setLoadingOlder(true);
    try {
      const page = await loadHistory(channel, oldest.id, CHUNK);
      qc.setQueryData<Conversation>(key, (old) => old ? addOlder(old, page.events, page.hasMore) : old);
    } finally {
      busy.current = false;
      setLoadingOlder(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [qc, channel, scope]);
  /** U24: away from the head, the next CHUNK newer posts; fewer than CHUNK means the head is reached */
  const loadNewer = useCallback(async () => {
    const prev = qc.getQueryData<Conversation>(key);
    const last = prev?.events[prev.events.length - 1];
    if (!prev || !last || isAtHead(prev) || busy.current) return;
    busy.current = true;
    setLoadingNewer(true);
    try {
      const newer = await pollAfter(channel, last.id, CHUNK);
      qc.setQueryData<Conversation>(key, (old) => old ? addNewer(old, newer, newer.length < CHUNK) : old);
    } finally {
      busy.current = false;
      setLoadingNewer(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [qc, channel, scope]);
  /** U24: a post not in the window — read AROUND posts on each side of it and show that piece. False: not found. */
  const loadAround = useCallback(async (id: string): Promise<boolean> => {
    const after = await pollAfter(channel, id, AROUND);
    const shown = after.filter((e) => e.type.startsWith('workspace.message'));
    const before = shown.length ? await loadHistory(channel, shown[0].id, AROUND + 1) : await loadHistory(channel, undefined, FIRST);
    const win = aroundWindow(before.events, before.hasMore, after);
    if (!win.events.some((e) => e.id === id)) return false;
    qc.setQueryData<Conversation>(key, win);
    return true;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [qc, channel, scope]);
  /** U24: 「最新へ戻る」 — the newest posts again */
  const backToHead = useCallback(async () => {
    const page = await loadHistory(channel, undefined, FIRST);
    qc.setQueryData<Conversation>(key, { events: mergeEvents([], page.events), hasMore: page.hasMore, atHead: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [qc, channel, scope]);
  return { ...query, loadOlder, loadingOlder, loadNewer, loadingNewer, loadAround, backToHead };
}

// ---------------------------------------------------------------- U1

export function useProjectDetail(pid: string | undefined) {
  const { scope } = useShell();
  return useQuery({ queryKey: qk.detail(scope, pid || ''), queryFn: () => getProject(pid as string), enabled: !!pid });
}

export function useTasks(pid: string) {
  const { scope } = useShell();
  const poll = useFallbackInterval(10_000);
  return useQuery({ queryKey: qk.tasks(scope, pid), queryFn: () => listTasks(pid), refetchInterval: poll });
}

export function useTask(pid: string, tid: string | undefined) {
  const { scope } = useShell();
  const poll = useFallbackInterval(10_000);
  return useQuery({ queryKey: qk.task(scope, pid, tid || ''), queryFn: () => getTask(pid, tid as string), enabled: !!tid, refetchInterval: poll });
}

export function usePlan(pid: string, tid: string | undefined) {
  const { scope } = useShell();
  return useQuery({ queryKey: qk.plan(scope, pid, tid || ''), queryFn: () => getDecomposition(pid, tid as string), enabled: !!tid });
}

export function useDeliverables(pid: string, tid: string, enabled: boolean) {
  const { scope } = useShell();
  return useQuery({ queryKey: qk.deliverables(scope, pid, tid), queryFn: () => deliverables(tid), enabled });
}

export function useTaskAudit(pid: string, tid: string, enabled: boolean) {
  const { scope } = useShell();
  return useQuery({ queryKey: qk.audit(scope, pid, tid), queryFn: () => taskAudit(pid, tid), enabled, retry: false });
}

export function useApproval(id: string | undefined) {
  const { scope } = useShell();
  return useQuery({ queryKey: qk.approval(scope, id || ''), queryFn: () => getApproval(id as string), enabled: !!id, staleTime: 5_000 });
}

export function useRoutingOf(eventId: string | undefined, enabled: boolean) {
  const { scope } = useShell();
  return useQuery({ queryKey: qk.routing(scope, eventId || ''), queryFn: () => routingOf(eventId as string), enabled: enabled && !!eventId, staleTime: 15_000, retry: false });
}

// ---------------------------------------------------------------- U2

/** The inbox. With no filter this is also the rail badge and the per-project badges (one source). */
export function useInbox(q: { kind?: string; project?: string; section?: string } = {}) {
  const { scope } = useShell();
  const poll = useFallbackInterval(15_000);
  return useQuery({ queryKey: qk.inbox(scope, q), queryFn: () => getInbox(q), refetchInterval: poll, staleTime: 10_000 });
}

export function useHomeSummary(since: string | null | undefined, enabled: boolean) {
  const { scope } = useShell();
  return useQuery({ queryKey: qk.home(scope, since || ''), queryFn: () => getHomeSummary(since), enabled, staleTime: 60_000 });
}
