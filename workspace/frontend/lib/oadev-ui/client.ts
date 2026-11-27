/**
 * OAdev new UI — API calls (U0b).
 *
 * Borrows the shared workspaceApi transport (token + bearer headers, one 401
 * refresh) the same way lib/oadev/projects-api.ts does, so lib/api.ts stays
 * untouched. The new shell configures workspaceApi itself; the legacy
 * WorkspaceProvider is never mounted under /w.
 */
import { workspaceApi } from '@/lib/api';
import type { EventPollResponse, NetworkDiscovery, ONMEvent } from '@/lib/types';

type Transport = {
  request<U>(path: string, options?: RequestInit): Promise<U>;
  refreshBearer(): Promise<string | null>;
};
const transport = workspaceApi as unknown as Transport;

function ws(): string {
  return workspaceApi.currentWorkspaceId();
}

export function configureClient(workspace: string, token: string, bearer: string) {
  workspaceApi.configure(workspace, token, bearer);
}

export function setClientBearer(bearer: string) {
  workspaceApi.setBearerToken(bearer);
}

/** Ask the signed-in identity for a fresh token (Firebase or workspace session). */
export function refreshBearer(): Promise<string | null> {
  return transport.refreshBearer();
}

/** The workspace-wide stream (no channel filter): one connection for the whole shell. */
export function streamUrl(): string {
  return withoutChannel(workspaceApi.getSSEUrl(''));
}

export function withoutChannel(url: string): string {
  const [head, query = ''] = url.split('?');
  const params = new URLSearchParams(query);
  params.delete('channel');
  const q = params.toString();
  return q ? `${head}?${q}` : head;
}

// ---------------------------------------------------------------------------
// Projects and the second column (prototype 13 sidebar read)
// ---------------------------------------------------------------------------

export interface ProjectBrief {
  id: string;
  name: string;
  status: string;
  brief_channel: string | null;
  notify_channel?: string | null;
}

export interface SidebarThread { id: string; name: string; title: string | null; last_event_at: number | null }
export interface SidebarChannel {
  id: string;
  name: string;
  title: string | null;
  status: string;
  brief: boolean;
  notify?: boolean;
  last_event_at: number | null;
  threads: SidebarThread[];
}
export interface SidebarCategory { id: string; name: string; position: number; channels: SidebarChannel[] }
export interface Sidebar {
  project: { id: string; name: string; status: string; brief_channel_id: string | null; notify_channel_id?: string | null };
  fixed: { tasks: { open: number; stalled: number }; docs: number; members: number };
  categories: SidebarCategory[];
  uncategorized: SidebarChannel[];
}

export async function listProjects(): Promise<ProjectBrief[]> {
  const data = await transport.request<{ projects: ProjectBrief[] }>(`/v1/projects?network=${encodeURIComponent(ws())}`);
  return data?.projects ?? [];
}

export function getSidebar(projectId: string): Promise<Sidebar> {
  return transport.request<Sidebar>(`/v1/projects/${encodeURIComponent(projectId)}/sidebar?network=${encodeURIComponent(ws())}`);
}

export function discover(): Promise<NetworkDiscovery> {
  return workspaceApi.discover();
}

/** Every channel of a sidebar, threads included, in display order. */
export function sidebarChannels(s: Sidebar): SidebarChannel[] {
  return [...s.categories.flatMap((c) => c.channels), ...s.uncategorized];
}

// ---------------------------------------------------------------------------
// Conversation
// ---------------------------------------------------------------------------

export const PAGE = 50;
const HIDDEN_TYPES = ['thinking', 'status', 'todos'];

/** Newest page first (desc), like the legacy UI's history load. */
export async function loadHistory(channel: string, before?: string): Promise<{ events: ONMEvent[]; hasMore: boolean }> {
  const r: EventPollResponse = await workspaceApi.loadMessageHistory(channel, { before, limit: PAGE });
  return { events: r.events, hasMore: r.has_more };
}

/** Forward poll after the newest known event (fallback while SSE is down). */
export async function pollAfter(channel: string, after: string): Promise<ONMEvent[]> {
  const r = await workspaceApi.pollEvents({ channel, type: 'workspace.message', after, limit: 200 });
  return r.events;
}

export function isShownMessage(e: ONMEvent): boolean {
  if (!e.type.startsWith('workspace.message')) return false;
  if (e.type === 'workspace.message.recalled') return false;
  const t = ((e.payload || {}) as Record<string, unknown>).message_type as string | undefined;
  return !t || !HIDDEN_TYPES.includes(t);
}

export function send(channel: string, content: string, me: { email: string; name: string }): Promise<ONMEvent> {
  return workspaceApi.sendMessage(channel, content, me.name, undefined, undefined, me.email || undefined);
}

// ---------------------------------------------------------------------------
// The shell switch (personal setting `oadev_ui`)
// ---------------------------------------------------------------------------

export type ShellChoice = 'new' | 'legacy';
export const SHELL_KEY = 'oadev_ui';

export async function getShellChoice(): Promise<ShellChoice | null> {
  const r = await workspaceApi.getPersonalSetting<{ shell?: ShellChoice }>(SHELL_KEY);
  const v = r.value?.shell;
  return v === 'new' || v === 'legacy' ? v : null;
}

export function putShellChoice(shell: ShellChoice): Promise<void> {
  return workspaceApi.putPersonalSetting(SHELL_KEY, { shell });
}
