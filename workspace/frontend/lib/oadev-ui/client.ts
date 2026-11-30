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
import type { PinRow } from './u21';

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
  /** U11-5: the chosen icon and the rail label; null = the defaults */
  icon?: { emoji: string; color: string } | null;
  label?: string | null;
  brief_channel: string | null;
  notify_channel?: string | null;
}

export interface SidebarThread { id: string; name: string; title: string | null; last_event_at: number | null; root_event_id?: string | null }
export interface SidebarChannel {
  id: string;
  name: string;
  title: string | null;
  status: string;
  brief: boolean;
  notify?: boolean;
  /** N3: the 作業連絡 channel (agents' work instructions) */
  work?: boolean;
  last_event_at: number | null;
  threads: SidebarThread[];
}
export interface SidebarCategory { id: string; name: string; position: number; channels: SidebarChannel[] }
export interface Sidebar {
  project: { id: string; name: string; status: string; brief_channel_id: string | null; notify_channel_id?: string | null;
    icon?: { emoji: string; color: string } | null; label?: string | null };
  fixed: { tasks: { open: number; stalled: number }; docs: number; members: number };
  /** U18: the brief channel and #通知, in the fixed section on top (never arranged) */
  pinned?: SidebarChannel[];
  categories: SidebarCategory[];
  uncategorized: SidebarChannel[];
  /** N3 (N-a): the 作業連絡 channel, in its own folded group */
  system?: SidebarChannel[];
}

export async function listProjects(): Promise<ProjectBrief[]> {
  const data = await transport.request<{ projects: ProjectBrief[] }>(`/v1/projects?network=${encodeURIComponent(ws())}`);
  return data?.projects ?? [];
}

export function getSidebar(projectId: string): Promise<Sidebar> {
  return transport.request<Sidebar>(`/v1/projects/${encodeURIComponent(projectId)}/sidebar?network=${encodeURIComponent(ws())}`);
}

/** speed-up (Kie 2026-11-30): every project's channel names in one call — for screens that only need to know which
 * project a channel belongs to and what it is called (Ctrl+K, 「その他」), instead of one sidebar per project. */
export interface ChannelIndexChannel { id: string; name: string; title: string | null; status: string; last_event_at: number | null;
  threads: { id: string; name: string; title: string | null; last_event_at: number | null }[] }
export interface ChannelIndexProject { id: string; name: string; status: string; channels: ChannelIndexChannel[] }
export async function channelIndex(): Promise<ChannelIndexProject[]> {
  const data = await transport.request<{ projects: ChannelIndexProject[] }>(`/v1/oadev/channel-index?network=${encodeURIComponent(ws())}`);
  return data?.projects ?? [];
}

export function discover(): Promise<NetworkDiscovery> {
  return workspaceApi.discover();
}

/** Every channel of a sidebar, threads included, in display order (U18: the fixed section first, each channel once). */
export function sidebarChannels(s: Sidebar): SidebarChannel[] {
  const pinned = s.pinned ?? [];
  const fixed = new Set(pinned.map((c) => c.id));
  return [...pinned, ...[...s.categories.flatMap((c) => c.channels), ...s.uncategorized, ...(s.system ?? [])].filter((c) => !fixed.has(c.id))];
}

/** U18: the server lists the fixed section's channels where they are too (for API clients); the screen shows them once. */
export function withoutPinned(s: Sidebar, list: SidebarChannel[]): SidebarChannel[] {
  const fixed = new Set((s.pinned ?? []).map((c) => c.id));
  return fixed.size ? list.filter((c) => !fixed.has(c.id)) : list;
}

// ---------------------------------------------------------------------------
// Conversation
// ---------------------------------------------------------------------------

export const PAGE = 50;
const HIDDEN_TYPES = ['thinking', 'status', 'todos'];

/** Newest page first (desc), like the legacy UI's history load. */
export async function loadHistory(channel: string, before?: string, limit: number = PAGE): Promise<{ events: ONMEvent[]; hasMore: boolean }> {
  const r: EventPollResponse = await workspaceApi.loadMessageHistory(channel, { before, limit });
  return { events: r.events, hasMore: r.has_more };
}

/** Forward poll after the newest known event (fallback while SSE is down). */
export async function pollAfter(channel: string, after: string, limit = 200): Promise<ONMEvent[]> {
  const r = await workspaceApi.pollEvents({ channel, type: 'workspace.message', after, limit });
  return r.events;
}

export function isShownMessage(e: ONMEvent): boolean {
  if (!e.type.startsWith('workspace.message')) return false;
  if (e.type === 'workspace.message.recalled') return false;
  const t = ((e.payload || {}) as Record<string, unknown>).message_type as string | undefined;
  return !t || !HIDDEN_TYPES.includes(t);
}

/** U12-2: a file attached to a post (the legacy UI's shape, kept in payload.attachments). */
export interface PostAttachment { fileId: string; filename: string; contentType: string; url: string }

export function send(channel: string, content: string, me: { email: string; name: string }, attachments?: PostAttachment[], replyTo?: string): Promise<ONMEvent> {
  return workspaceApi.sendMessage(channel, content, me.name, undefined, attachments && attachments.length ? attachments : undefined, me.email || undefined,
    undefined, replyTo);   // U14-3: a reply quotes that post (the server stamps metadata.reply_to)
}

/**
 * U15-2: a post with quotes embedded (payload.quotes, the text carrying them as blockquotes). reply_to is the first
 * quote, so the server still stamps metadata.reply_to for agents and other clients.
 */
export function sendComposed(channel: string, content: string, me: { email: string; name: string }, attachments: PostAttachment[] | undefined,
  quotes: import('./u15').QuoteRef[]): Promise<ONMEvent> {
  return workspaceApi.sendEvent({
    type: 'workspace.message.posted',
    source: `human:${me.email || me.name}`,
    target: `channel/${channel}`,
    payload: {
      content, sender_type: 'human', sender_name: me.name,
      ...(me.email ? { sender_id: me.email, sender_email: me.email } : {}),
      ...(attachments && attachments.length ? { attachments } : {}),
      // reply_to only for a post of this conversation (the server refuses others); quotes from elsewhere are carried as quotes
      ...(quotes.length ? { quotes } : {}),
      ...(() => { const here = quotes.find((q) => !q.channel || q.channel === channel); return here ? { reply_to: here.message_id } : {}; })(),
    },
    visibility: 'channel',
  }) as Promise<ONMEvent>;
}

/** U14-3: reactions on posts (8 emoji, people's chat posts only) and recalling one's own post — the upstream APIs. */
export function getReactions(ids: string[]): Promise<Record<string, { emoji: string; count: number; mine: boolean }[]>> {
  return ids.length ? workspaceApi.getReactions(ids.slice(-200)) : Promise.resolve({});
}
export function setReaction(id: string, emoji: string, active: boolean) {
  return workspaceApi.setReaction(id, emoji, active);
}
export function recallPost(id: string) {
  return workspaceApi.recallMessage(id);
}

/** U12-2: upload one file into the channel (POST /v1/files, as the legacy composer did). */
export async function uploadAttachment(file: File, channel: string, onProgress?: (fraction: number) => void): Promise<PostAttachment> {
  const f = await workspaceApi.uploadFile(file, channel, { onProgress });
  // the stored url carries no credential (the legacy one appended ?token=, which would put the workspace token
  // into every post); the screen fetches the file with the session's own credentials
  return { fileId: f.id, filename: f.filename, contentType: f.contentType, url: workspaceApi.getFileUrl(f.id).split('?')[0] };
}

/** U12-2: the attachments a post carries (payload.attachments, either spelling of the keys). */
export function attachmentsOf(e: ONMEvent): PostAttachment[] {
  const p = (e.payload || {}) as Record<string, unknown>;
  const raw = (p.attachments || (e.metadata as Record<string, unknown> | undefined)?.attachments || []) as Record<string, unknown>[];
  return Array.isArray(raw) ? raw.map((a) => ({
    fileId: String(a.fileId || a.file_id || ''), filename: String(a.filename || a.name || ''),
    contentType: String(a.contentType || a.content_type || ''), url: String(a.url || ''),
  })).filter((a) => a.fileId) : [];
}

/** The name to show: the upload stores a path (people/<who>/20261128_112829_name.png) — the last part, without the stamp. */
export function attachmentName(filename: string): string {
  const last = (filename || '').split('/').pop() || filename;
  return last.replace(/^\d{8}_\d{6}_/, '') || last;
}

export function downloadAttachment(a: PostAttachment): Promise<void> {
  return workspaceApi.downloadFile(a.fileId, attachmentName(a.filename));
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

/**
 * The shell (Kie, 2026-11-28, stage 2): always the new UI. The stage-1 way back (?legacy=1, 「旧 UI で開く」,
 * 設定 › 表示, the user-menu switch) is gone, and a "legacy" saved before is no longer honoured.
 */
export const DEFAULT_SHELL: ShellChoice = 'new';

/** The shell a person gets: the new UI, whatever was saved. */
export function effectiveShell(_saved?: ShellChoice | null): ShellChoice {
  return DEFAULT_SHELL;
}

export function putShellChoice(shell: ShellChoice): Promise<void> {
  return patchUiSetting({ shell });   // keeps home_seen_at
}

// ---------------------------------------------------------------------------
// U1: projects, tasks, decomposition, approvals, routing
// ---------------------------------------------------------------------------

const net = () => encodeURIComponent(ws());
const post = <T>(path: string, body: Record<string, unknown>) =>
  transport.request<T>(path, { method: 'POST', body: JSON.stringify({ network: ws(), ...body }) });

export interface Member { id: string; kind: 'human' | 'agent'; ref: string; role: string; display_name?: string | null; agent_name?: string }
/** N3 (N-b): what #通知 carries */
export interface NotifySettings { action: boolean; closing: boolean; done: boolean; approval_result: boolean }
export const NOTIFY_KEYS: (keyof NotifySettings)[] = ['action', 'closing', 'done', 'approval_result'];
export interface ProjectDetail extends ProjectBrief { members: Member[]; can_edit: boolean; repos?: string[]; wip_limits?: Record<string, number>; notify_settings?: NotifySettings }

export function createProject(name: string): Promise<ProjectDetail> {
  // U19: a new project starts with the default organisation (the creator represents each role until changed)
  return post<ProjectDetail>('/v1/projects', { name, create_channels: true, org_template: true });
}

export function getProject(pid: string): Promise<ProjectDetail> {
  return transport.request<ProjectDetail>(`/v1/projects/${encodeURIComponent(pid)}?network=${net()}`);
}

export interface Assignee { member_id: string | null; kind: string | null; ref: string; display_name?: string | null; model?: string | null }
export interface TaskRow {
  id: string; project_id: string; title: string; status: string; note: string | null; channel: string | null;
  assignee: Assignee | null; requested_at: string | null; started_at: string | null; completed_at: string | null;
  last_transition_at: string | null; stalled: boolean; requested_by: string | null;
  /** Kie 2026-12-01: the work's state (status is the assignee's own progress); closed_at = when the work really closed */
  work_state?: 'requested' | 'accepted' | 'in_progress' | 'awaiting_approval' | 'awaiting_verification' | 'returned' | 'done' | 'declined';
  closed_at?: string | null;
  /** N3 (§6.2): its work was returned (the next attempt is another task) */
  returned?: boolean;
  sub_tasks?: { decomposition_id: string; status: string; items: number; settled: number; final_check: string; final_status: string; stages?: Record<string, number> } | null;
  issue_ref?: IssueRef | null;
  planned_start?: string | null;
  due_date?: string | null;
  /** what the caller may do with this task now (the server's list; U23: the card's quick step) */
  actions?: string[];
}
export interface IssueRef { repo: string; number: number; url: string | null }

export async function listTasks(pid: string): Promise<TaskRow[]> {
  const d = await transport.request<{ tasks: TaskRow[] }>(`/v1/projects/${encodeURIComponent(pid)}/tasks?network=${net()}&limit=200`);
  return d?.tasks ?? [];
}

export interface TaskAction { name: string; method: string; path: string; needs: string[] }
export interface TaskDetail {
  task: TaskRow;
  parent: { id: string; title: string; status: string } | null;
  children: {
    decomposition_id: string; version: number; status: string; confirmation: string; final_check: string; final_status: string;
    count: number; by_status: Record<string, number>;
    items: { key: string; title: string; status: string; task_id: string | null; assignee: string | null; attempt: number; after?: string[]; waiting_on?: string[] }[];
  } | null;
  item: { decomposition_id: string; key: string; status: string; attempt: number } | null;
  gate: { run_id: string; step_key: string; approval_id: string } | null;
  /** N3 (§6.2): a returned item's attempts point at each other */
  attempts?: { previous: { task_id: string | null; attempt: number; note: string | null } | null;
    next: { task_id: string; attempt: number; note: string | null } | null } | null;
  channel: { id: string; own: boolean; status: string | null } | null;
  actions: TaskAction[];
  blocked: { name: string; reason_code: string }[];
  next: { actor: string | null; action: string; waiting_since: string | null; ready?: boolean } | null;
  /** Kie 2026-12-01: when the turn is a check, what is to be checked and the things to look at */
  review?: TaskReview | null;
  can_edit?: boolean;
}

export interface TaskReview {
  kind: 'gate' | 'plan' | 'final' | 'verify' | 'accept';
  action: string; actor: string | null; work_by: string | null; mine: boolean; what?: string; approval_id?: string | null;
  run?: { id: string; name: string | null; step: string };
  plan?: { id: string; version: number; proposed_by: string | null };
  report?: { text: string; by: string; at: number; event_id: string; report: boolean } | null;
}

export function getTask(pid: string, tid: string): Promise<TaskDetail> {
  return transport.request<TaskDetail>(`/v1/projects/${encodeURIComponent(pid)}/tasks/${encodeURIComponent(tid)}?network=${net()}`);
}

export function createTask(pid: string, body: { title: string; member_id: string; note?: string; create_channel: boolean; category_id?: string | null; client_request_id: string }) {
  return post<{ task: TaskRow }>(`/v1/projects/${encodeURIComponent(pid)}/tasks`, body);
}

/** Run one of the task's `actions` exactly as the read API described it. */
export function runAction(a: TaskAction, body: Record<string, unknown> = {}): Promise<unknown> {
  const path = a.path.startsWith('/v1/') ? a.path : `/v1${a.path}`;
  if (a.method === 'DELETE') return transport.request(`${path}?network=${net()}`, { method: 'DELETE' });
  return transport.request(path, { method: a.method, body: JSON.stringify({ network: ws(), ...body }) });
}

export interface Approval { id: string; status: string; title?: string; description?: string; requested_by?: string; created_at?: string; resolved_by?: string | null }
export function getApproval(id: string): Promise<Approval> {
  return transport.request<Approval>(`/v1/approvals/${encodeURIComponent(id)}?network=${net()}`);
}
export function decideApproval(id: string, decision: 'approve' | 'reject', note?: string): Promise<unknown> {
  return post(`/v1/approvals/${encodeURIComponent(id)}/${decision}`, note ? { note } : {});
}

/** U19: a role called with @<handle>, and who it reaches (null = nobody usable on the role) */
export interface TeamCall { unit_id: string; name: string; handle: string; representative: { kind: 'agent' | 'human'; ref: string; label: string } | null }
export interface RoutingPreview { targets: string[] | null; rule: string; certain: boolean; reason: string | null; participants: string[]; blocked?: string[]; needs_approval?: string[]; offline?: string[]; unknown?: string[]; teams?: TeamCall[] }
export function routingPreview(channel: string, content: string): Promise<RoutingPreview> {
  const q = new URLSearchParams({ network: ws(), channel, content });
  return transport.request<RoutingPreview>(`/v1/oadev/routing/preview?${q}`);
}
export interface RoutingResult { target_agents: string[]; woke_nobody: boolean; holds: { agent: string; released_at: string | null; outcome: string | null }[]; offline?: string[]; unknown?: string[] }
export function routingOf(eventId: string): Promise<RoutingResult> {
  return transport.request<RoutingResult>(`/v1/oadev/routing/${encodeURIComponent(eventId)}?network=${net()}`);
}

export function createThread(channelId: string, rootEventId: string, title?: string): Promise<{ created: boolean; thread: { id: string; name: string } }> {
  return post(`/v1/oadev/channels/${encodeURIComponent(channelId)}/threads`, { root_event_id: rootEventId, ...(title ? { title } : {}) });
}
/** U15-3: the post a thread was made from (shown at the thread's top), and the parent channel. */
export function getThreadRoot(threadId: string): Promise<{ thread: { id: string; name: string; title: string | null }; parent: { id: string; name: string; title: string | null }; root: ONMEvent | null }> {
  return transport.request(`/v1/oadev/threads/${encodeURIComponent(threadId)}/root?network=${net()}`);
}

/** U21: a channel's pinned posts (shared in the channel), newest first. */
export function listPins(channel: string): Promise<{ pins: PinRow[]; limit: number }> {
  return transport.request(`/v1/oadev/channels/${encodeURIComponent(channel)}/pins?network=${net()}`);
}
/** U21: pin or unpin a post of the channel; answers the channel's pins after the change. */
export function setPin(channel: string, eventId: string, on: boolean): Promise<{ pins: PinRow[]; limit: number }> {
  const path = `/v1/oadev/channels/${encodeURIComponent(channel)}/pins`;
  return on ? post(path, { event_id: eventId })
    : transport.request(`${path}/${encodeURIComponent(eventId)}?network=${net()}`, { method: 'DELETE' });
}

export function stopAgent(agent: string): Promise<unknown> {
  return workspaceApi.sendAgentControl(agent, 'stop');
}

export interface DocRef { id: string; relation: string; to_doc_id: string; note: string | null; to?: { id: string; title?: string; status?: string } | null; to_is_current?: boolean }
export async function deliverables(taskId: string): Promise<DocRef[]> {
  const q = new URLSearchParams({ network: ws(), from_kind: 'task', from_id: taskId });
  const d = await transport.request<{ references?: DocRef[] }>(`/v1/oadev/doc-references?${q}`);
  return (d?.references ?? []).filter((r) => r.relation === 'deliverable');
}

export interface AuditRow { id: string; action: string; actor: { kind: string; ref: string | null; label: string | null }; created_at: string; reason: string | null }
export async function taskAudit(pid: string, tid: string): Promise<AuditRow[]> {
  const q = new URLSearchParams({ network: ws(), target_id: tid, limit: '100' });
  const d = await transport.request<{ entries?: AuditRow[] }>(`/v1/projects/${encodeURIComponent(pid)}/audit?${q}`);
  return d?.entries ?? [];
}

export interface PlanItem {
  id: string; key: string; attempt: number; status: string; title: string; assignee: string | null;
  task: { id: string; status: string; title: string } | null;
  input_doc?: { id: string; version: number | null } | null;
  after?: string[]; waiting_on?: string[]; stage?: string;
  verifications: { result: string; verifier: string; note: string | null; verified_at: string | null }[];
}
export interface Plan {
  id: string; version: number; status: string; confirmation: string; note: string | null; created_at: string | null;
  items: PlanItem[]; settled: boolean;
  final_check: { level: string; status: string; approval_id: string | null; checked_by: string | null };
}
export interface Decomposition {
  parent: { id: string; title: string; status: string; assignee: string | null; depth: number; sub_task_of: string | null };
  current: Plan | null;
  history: { id: string; version: number; status: string }[];
  can_complete: boolean;
}
export function getDecomposition(pid: string, tid: string): Promise<Decomposition> {
  return transport.request<Decomposition>(`/v1/projects/${encodeURIComponent(pid)}/tasks/${encodeURIComponent(tid)}/decomposition?network=${net()}`);
}

// ---------------------------------------------------------------------------
// U2: inbox, home summary, the UI setting (shell + home_seen_at)
// ---------------------------------------------------------------------------

export type InboxKind = 'approval' | 'final_check' | 'verification' | 'acceptance' | 'stall' | 'mention' | 'notice' | 'no_approver';
/** U9 A-2: the fixed order — a person's judgement first, stalls last */
export const INBOX_KINDS: InboxKind[] = ['approval', 'final_check', 'verification', 'acceptance', 'mention', 'stall', 'notice', 'no_approver'];
export interface InboxItem {
  id: string; kind: InboxKind; stalled: boolean;
  ref: { project_id: string | null; task_id?: string; channel?: string | null; approval_id?: string | null; notification_id?: string; link?: string | null };
  summary: { what: string; where: string | null; who: string | null; excerpt?: string };
  /** N2 (theme 18): more than one person may do it (a verification: the parent's assignee or an owner) */
  shared?: boolean;
  /** N3 (theme 8): what an approval is about — a plan, a workflow gate, a final check */
  about?: { kind: 'plan' | 'final' | 'gate'; label: string };
  actions: TaskAction[]; occurred_at: string | null; waiting_since: string | null;
  details?: unknown; risk?: string | null;
  /** N1: red (action) or blue (info); which section; a read notice (still listed, uncounted); a reminded stall */
  level?: 'action' | 'info'; section?: 'action' | 'stopped' | 'info'; read?: boolean; reminded?: boolean;
}
export interface InboxCounts { total: number; by_kind: Record<InboxKind, number>; by_project: Record<string, number>; signals?: import('./n1').Signals }
export interface InboxPage { items: InboxItem[]; counts: InboxCounts; cursor: string | null }

export function getInbox(q: { kind?: string; project?: string; section?: string; cursor?: string; limit?: number } = {}): Promise<InboxPage> {
  const p = new URLSearchParams({ network: ws() });
  if (q.kind) p.set('kind', q.kind);
  if (q.section) p.set('section', q.section);
  if (q.project) p.set('project', q.project);
  if (q.cursor) p.set('cursor', q.cursor);
  p.set('limit', String(q.limit ?? 200));
  return transport.request<InboxPage>(`/v1/oadev/inbox?${p}`);
}

export interface HomeSummary {
  since: string; until: string;
  completed: { count: number; items: { id: string; title: string; project_id: string; project: string | null; by: string | null; at: string | null }[] };
  decisions: { count: number; items: { kind: string; what: string; result: string; by: string | null; at: string | null }[] };
  issues: { count: number; items: { id: string; number: number | null; title: string; at: string | null }[] };
  cost: { input_tokens: number; output_tokens: number; reported_usd: number | null; records: number; scope?: string };
}
export function getHomeSummary(since?: string | null, until?: string, limit?: number): Promise<HomeSummary> {
  const p = new URLSearchParams({ network: ws() });
  if (since) p.set('since', since);
  if (until) p.set('until', until);
  if (limit) p.set('limit', String(limit));
  return transport.request<HomeSummary>(`/v1/oadev/home/summary?${p}`);
}

export interface UiSetting { shell?: ShellChoice; home_seen_at?: string }
export async function getUiSetting(): Promise<UiSetting> {
  const r = await workspaceApi.getPersonalSetting<UiSetting>(SHELL_KEY);
  return r.value ?? {};
}
/** Merge into the stored value (the setting holds the shell choice and home_seen_at together). */
export async function patchUiSetting(patch: UiSetting): Promise<void> {
  const cur = await getUiSetting().catch(() => ({} as UiSetting));
  await workspaceApi.putPersonalSetting(SHELL_KEY, { ...cur, ...patch });
}

export function markSignalsRead(channel: string): Promise<number> {
  return workspaceApi.markChannelSignalsRead(channel);
}
/** N1: one notice read (the inbox row's 「既読にする」). */
export function markNotificationRead(id: string): Promise<unknown> {
  return transport.request(`/v1/notifications/${encodeURIComponent(id)}/read?network=${net()}`, { method: 'PATCH' });
}
/** N1: every notice read (the notices section's 「すべて既読」). */
export function markAllNotificationsRead(): Promise<unknown> {
  return transport.request(`/v1/notifications/read-all?network=${net()}`, { method: 'PATCH' });
}

// ---------------------------------------------------------------------------
// U3-U4: project settings, GitHub Issues (read-only), decomposition, reassignment
// ---------------------------------------------------------------------------

/** U11-6: the person's own folders of projects in the rail (personal setting, like Discord's server folders). */
export const FOLDERS_KEY = 'oadev_project_folders';
export async function getProjectFolders(): Promise<import('./u11').Folders> {
  const r = await workspaceApi.getPersonalSetting<import('./u11').Folders>(FOLDERS_KEY);
  return { folders: r.value?.folders ?? [], order: r.value?.order ?? [] };
}
export function putProjectFolders(value: import('./u11').Folders): Promise<void> {
  return workspaceApi.putPersonalSetting(FOLDERS_KEY, value);
}

export function patchProject(pid: string, patch: { repos?: string[]; wip_limits?: Record<string, number>; icon?: { emoji: string; color: string } | null; label?: string | null; notify_settings?: Partial<NotifySettings> }): Promise<ProjectDetail> {
  return transport.request<ProjectDetail>(`/v1/projects/${encodeURIComponent(pid)}`, { method: 'PATCH', body: JSON.stringify({ network: ws(), ...patch }) });
}

export interface IssueRow {
  repo: string; number: number; title: string; state: string | null; labels: string[]; user: string | null;
  created_at: string | null; updated_at: string | null; url: string | null; excerpt: string;
  task: { id: string; title: string; status: string; assignee: string | null } | null;
}
export interface IssueList { connected: boolean; repos: string[]; items: IssueRow[]; errors: { repo: string; status: number | null }[] }
export function listIssues(pid: string, q: { repo?: string; state?: string } = {}): Promise<IssueList> {
  const p = new URLSearchParams({ network: ws() });
  if (q.repo) p.set('repo', q.repo);
  if (q.state) p.set('state', q.state);
  return transport.request<IssueList>(`/v1/projects/${encodeURIComponent(pid)}/issues?${p}`);
}
export function startIssue(pid: string, body: { repo: string; number: number; member_id: string; title?: string; create_channel: boolean; client_request_id: string }) {
  return post<{ task: TaskRow }>(`/v1/projects/${encodeURIComponent(pid)}/issues/start`, body);
}

export interface DecomposeItem { key: string; title: string; member_id: string; requirement?: string; after?: string[] }
export function decompose(pid: string, tid: string, body: { items: DecomposeItem[]; confirmation?: string; final_check?: string; max_returns?: number; supersede?: boolean; adopt?: string[]; cancel?: string[] }) {
  return post(`/v1/projects/${encodeURIComponent(pid)}/tasks/${encodeURIComponent(tid)}/decompose`, body);
}
export function reassign(pid: string, tid: string, memberId: string) {
  return transport.request<{ task: TaskRow }>(`/v1/projects/${encodeURIComponent(pid)}/tasks/${encodeURIComponent(tid)}`,
    { method: 'PATCH', body: JSON.stringify({ network: ws(), member_id: memberId }) });
}

// ---------------------------------------------------------------------------
// U5: metrics, the cross-project overview, planned dates
// ---------------------------------------------------------------------------

export type Range = '14d' | '30d' | '90d';
export interface Wait { kind: 'plan' | 'verification' | 'final_check' | 'approval'; task_id: string | null; title: string; since: string | null }
export interface GanttRow {
  task_id: string; parent_id: string | null; title: string; status: string; assignee: string | null;
  planned_start: string | null; due_date: string | null; started_at: string | null; completed_at: string | null; overdue: boolean;
  /** U10 W1: a sub-task's item key, predecessors (item keys of its siblings) and stage */
  item_key?: string | null; after?: string[]; stage?: string | null;
}
export interface Metrics {
  range_days: number; generated_at: string;
  now: { wip: { requested: number; accepted: number; in_progress: number }; waits: { count: number; oldest_since: string | null; items: Wait[] };
    age: { median: number | null; p85: number | null; max: number | null }; stalled: number };
  cfd: { date: string; requested: number; accepted: number; in_progress: number; done: number }[];
  burndown: { date: string; remaining: number }[];
  throughput: { date: string; done: number }[];
  cycle: { points: { task_id: string; title: string; completed_at: string; hours: number }[]; median: number | null; p85: number | null };
  load: { assignee: string; requested: number; accepted: number; in_progress: number }[];
  cost: { date: string; input_tokens: number; output_tokens: number }[];
  cost_reported_usd: number | null;
  gantt: GanttRow[];
  /** U9 B-9: the period every figure covers */
  period?: Period;
  cost_totals?: { input_tokens: number; output_tokens: number; reported_usd: number | null; records: number };
}
export function getMetrics(pid: string, range: Range = '30d'): Promise<Metrics> {
  return transport.request<Metrics>(`/v1/projects/${encodeURIComponent(pid)}/metrics?network=${net()}&range=${range}`);
}
export interface OverviewRow {
  project_id: string; name: string; open: number; in_progress: number; stalled: number; waits: number; oldest_wait_since: string | null;
  throughput_7d: number; cycle_median_30d_hours: number | null; oldest_item_since: string | null; tokens_7d: number; last_activity: string | null;
  status?: string;
  /** U10: the project's roll-up progress (duration-weighted, from task states); null when no task has a period */
  progress_pct?: number | null; progress_counted?: number; progress_excluded?: number;
}
export function getOverview(includeClosed = false): Promise<{ rows: OverviewRow[]; generated_at: string }> {
  return transport.request(`/v1/oadev/overview?network=${net()}${includeClosed ? '&include_closed=true' : ''}`);
}
export function patchTaskDates(pid: string, tid: string, patch: { planned_start?: string | null; due_date?: string | null }) {
  return transport.request<{ task: TaskRow }>(`/v1/projects/${encodeURIComponent(pid)}/tasks/${encodeURIComponent(tid)}`,
    { method: 'PATCH', body: JSON.stringify({ network: ws(), ...patch }) });
}

// ---------------------------------------------------------------------------
// U6: documents, knowledge, one search, team (assignments), workflows
// ---------------------------------------------------------------------------

const enc = encodeURIComponent;
const send2 = <T>(path: string, method: string, body: Record<string, unknown> = {}) =>
  transport.request<T>(path, { method, body: JSON.stringify({ network: ws(), ...body }) });

export interface DocBrief { id: string; title: string; slug: string | null; status: string; current_version: number }
export interface DocMeta {
  id: string; project: { id: string; name: string } | null; shared: boolean; kind: 'instruction' | 'reference'; title: string;
  slug: string | null; status: string; format: string; tags: string[]; current_version: number; is_current: boolean;
  superseded_by: DocBrief | null; latest: DocBrief | null; content_size: number | null;
  created_by: string; created_at: string | null; updated_by: string | null; updated_at: string | null;
  can_edit: boolean; can_manage: boolean; match?: { fields: string[]; snippet: string | null };
}
export interface DocVersionMeta { version: number; title: string; content_hash: string; content_size: number; note: string | null; created_by: string; created_at: string | null }
export interface DocFull { doc: DocMeta; version: DocVersionMeta; body: string }
export interface Referrer { id: string; from_kind: string; from_id: string; relation: string | null; pinned_version: number | null; note: string | null;
  from: { kind: string; id: string; label: string; project_id: string | null; status: string } | null; missing: boolean; created_at: string | null }

export function listDocs(pid: string, q: { kind?: string; q?: string; shared?: boolean } = {}): Promise<{ docs: DocMeta[]; total: number }> {
  const p = new URLSearchParams({ network: ws(), limit: '200' });
  if (q.kind) p.set('kind', q.kind);
  if (q.q) p.set('q', q.q);
  if (q.shared) { p.set('project', 'none'); return transport.request(`/v1/oadev/docs?${p}`); }
  return transport.request(`/v1/projects/${enc(pid)}/docs?${p}`);
}
export function getDoc(doc: string, version?: number): Promise<DocFull> {
  return version ? transport.request(`/v1/oadev/docs/${enc(doc)}/versions/${version}?network=${net()}`)
    : transport.request(`/v1/oadev/docs/${enc(doc)}?network=${net()}`);
}
export function docVersions(doc: string): Promise<{ doc: DocMeta; versions: DocVersionMeta[] }> {
  return transport.request(`/v1/oadev/docs/${enc(doc)}/versions?network=${net()}`);
}
export function docReferrers(doc: string): Promise<{ referrers: Referrer[] }> {
  return transport.request(`/v1/oadev/docs/${enc(doc)}/referrers?network=${net()}`);
}
export function createDoc(pid: string, body: { kind: string; title: string; body: string; tags?: string[]; note?: string }): Promise<DocFull> {
  return post(`/v1/projects/${enc(pid)}/docs`, body);
}
export function updateDoc(doc: string, body: { expected_version: number; title?: string; body?: string; note?: string }): Promise<DocFull> {
  return send2(`/v1/oadev/docs/${enc(doc)}`, 'PUT', body);
}
export function supersedeDoc(doc: string, by: string | null) {
  return post(`/v1/oadev/docs/${enc(doc)}/supersede`, { superseded_by: by });
}
export function archiveDoc(doc: string) {
  return transport.request(`/v1/oadev/docs/${enc(doc)}?network=${net()}`, { method: 'DELETE' });
}

export interface KnowledgeRow {
  id: string; slug: string; folder_path: string; title: string; description: string | null; content_size: number | null;
  created_by: string; updated_by: string | null; updated_at: string | null; owner?: string | null; owner_label?: string | null;
  visibility?: string | null; effective_visibility?: string; can_manage?: boolean; content?: string;
}
export function listKnowledge(): Promise<{ entries: KnowledgeRow[]; total: number }> {
  return transport.request(`/v1/knowledge?network=${net()}&limit=500`);
}
export function getKnowledge(id: string): Promise<KnowledgeRow> {
  return transport.request(`/v1/knowledge/${enc(id)}`);
}
/** Upstream wants a folder to exist before an entry goes in; creating one is idempotent, parents first. */
export function folderChain(path: string | undefined): string[] {
  const parts = (path || '').split('/').map((p) => p.trim()).filter(Boolean);
  return parts.map((_, i) => parts.slice(0, i + 1).join('/'));
}
async function ensureFolder(path: string | undefined) {
  for (const p of folderChain(path)) await post('/v1/knowledge-folders', { path: p });
}
export async function createKnowledge(body: { title: string; content: string; description?: string; folder_path?: string; visibility?: string }): Promise<KnowledgeRow> {
  await ensureFolder(body.folder_path);
  return post('/v1/knowledge', { source: 'human:user', ...body });
}
export async function updateKnowledge(id: string, body: { title?: string; content?: string; description?: string; folder_path?: string; visibility?: string }): Promise<KnowledgeRow> {
  await ensureFolder(body.folder_path);
  return send2(`/v1/knowledge/${enc(id)}`, 'PUT', { source: 'human:user', ...body });
}

export interface SearchHit { kind: 'doc' | 'knowledge'; id: string; title: string; where: string | null; shared?: boolean; project_id?: string | null; snippet: string | null; slug: string | null; updated_at: string | null }
export function unifiedSearch(q: string, o: { project?: string; kinds?: string; limit?: number } = {}): Promise<{ hits: SearchHit[]; counts: { doc: number; knowledge: number } }> {
  const p = new URLSearchParams({ network: ws(), q, limit: String(o.limit ?? 20) });
  if (o.project) p.set('project', o.project);
  if (o.kinds) p.set('kinds', o.kinds);
  return transport.request(`/v1/oadev/search?${p}`);
}

export interface AssignmentRow {
  id: string; phase: string; assignee: Assignee | null; status: string; note: string | null; decline_reason: string | null;
  requested_at: string | null; responded_at: string | null; started_at: string | null; completed_at: string | null;
  last_transition_at: string | null; stalled: boolean; actions: string[];
}
export function listAssignments(pid: string): Promise<{ phases: string[]; assignments: AssignmentRow[] }> {
  return transport.request(`/v1/projects/${enc(pid)}/assignments?network=${net()}`);
}
export function assignmentAction(pid: string, aid: string, action: string, reason?: string) {
  return post(`/v1/projects/${enc(pid)}/assignments/${enc(aid)}/${action}`, reason ? { reason } : {});
}
export function createAssignment(pid: string, body: { phase: string; member_id: string; note?: string }) {
  return post(`/v1/projects/${enc(pid)}/assignments`, body);
}
export function patchAssignment(pid: string, aid: string, body: { member_id?: string; note?: string }) {
  return send2(`/v1/projects/${enc(pid)}/assignments/${enc(aid)}`, 'PATCH', body);
}
export function deleteAssignment(pid: string, aid: string) {
  return transport.request(`/v1/projects/${enc(pid)}/assignments/${enc(aid)}?network=${net()}`, { method: 'DELETE' });
}
export function addMember(pid: string, body: { kind: 'human' | 'agent'; ref: string; role?: string }) {
  return post(`/v1/projects/${enc(pid)}/members`, body);
}
export function removeMember(pid: string, kind: string, ref: string) {
  return transport.request(`/v1/projects/${enc(pid)}/members/${enc(kind)}/${enc(ref)}?network=${net()}`, { method: 'DELETE' });
}

export interface WfStepSpec { key: string; title?: string | null; phase: string; requires_approval?: boolean; approval_floor?: string | null; note?: string | null }
export interface WfDef { id: string; project_id: string; name: string; description: string | null; steps: WfStepSpec[]; version: number; max_returns: number | null; status: string; updated_at: string | null }
export interface WfAttempt {
  step_key: string; attempt: number; status: string; note: string | null; started_at: string | null; finished_at: string | null;
  task: { id: string; title: string; status: string; assignee: string | null } | null;
  approval: { id: string; status: string; required_role: string | null; resolved_by: string | null } | null;
}
export interface WfRun {
  id: string; project_id: string; definition_id: string; name: string; status: string; current_step: string | null;
  return_count: number; max_returns: number | null; channel: string | null; note: string | null; started_by: string; started_at: string | null; finished_at: string | null;
  steps?: (WfStepSpec & { state: WfAttempt | null })[]; attempts?: WfAttempt[];
}
export function listWorkflows(pid: string): Promise<{ workflows: WfDef[]; can_manage: boolean }> {
  return transport.request(`/v1/projects/${enc(pid)}/workflows?network=${net()}`);
}
export function listRuns(pid: string): Promise<{ runs: WfRun[]; can_manage: boolean }> {
  return transport.request(`/v1/projects/${enc(pid)}/workflow-runs?network=${net()}`);
}
export function getRun(rid: string): Promise<{ run: WfRun; can_manage: boolean }> {
  return transport.request(`/v1/oadev/workflow-runs/${enc(rid)}?network=${net()}`);
}
export function createWorkflow(pid: string, body: { name: string; description?: string; steps: WfStepSpec[]; max_returns?: number }) {
  return post(`/v1/projects/${enc(pid)}/workflows`, body);
}
export function archiveWorkflow(wid: string) {
  return transport.request(`/v1/oadev/workflows/${enc(wid)}?network=${net()}`, { method: 'DELETE' });
}
export function startRun(wid: string, note?: string): Promise<{ run: WfRun }> {
  return post(`/v1/oadev/workflows/${enc(wid)}/runs`, note ? { note } : {});
}
export function runAct(rid: string, act: 'advance' | 'abort' | 'return' | 'skip', body: { reason?: string; to_step?: string; key?: string } = {}) {
  if (act === 'skip') return post(`/v1/oadev/workflow-runs/${enc(rid)}/steps/${enc(body.key || '')}/skip`, { reason: body.reason });
  return post(`/v1/oadev/workflow-runs/${enc(rid)}/${act}`, act === 'return' ? { to_step: body.to_step, reason: body.reason } : body.reason ? { reason: body.reason } : {});
}

// ---------------------------------------------------------------------------
// U7: settings — templates, environments, skills, machine principals
// ---------------------------------------------------------------------------

export interface Template { id: string; kind: 'project' | 'decomposition'; name: string; description: string | null; body: Record<string, unknown>; version: number; status: string; updated_by: string | null; updated_at: string | null }
export interface Expansion { id: string; project_id: string; template_version: number; started: boolean; expanded_by: string; expanded_at: string | null }
export function listTemplates(kind?: string): Promise<{ templates: Template[]; can_manage: boolean }> {
  return transport.request(`/v1/oadev/templates?network=${net()}${kind ? `&kind=${kind}` : ''}`);
}
export function getTemplate(tid: string): Promise<{ template: Template; expansions: Expansion[]; can_manage: boolean }> {
  return transport.request(`/v1/oadev/templates/${enc(tid)}?network=${net()}`);
}
export function createTemplate(body: { kind: string; name: string; description?: string; body: Record<string, unknown> }): Promise<{ template: Template }> {
  return post('/v1/oadev/templates', body);
}
export function updateTemplate(tid: string, body: { expected_version: number; name?: string; description?: string; body?: Record<string, unknown> }): Promise<{ template: Template; changed: boolean }> {
  return send2(`/v1/oadev/templates/${enc(tid)}`, 'PUT', body);
}
export function archiveTemplate(tid: string) {
  return transport.request(`/v1/oadev/templates/${enc(tid)}?network=${net()}`, { method: 'DELETE' });
}
export function expandTemplate(tid: string, body: { name: string; key?: string; bindings: Record<string, string>; start?: boolean }): Promise<{ expansion: { id: string; project_id: string }; project_id: string }> {
  return post(`/v1/oadev/templates/${enc(tid)}/expand`, body);
}
export function startExpansion(xid: string) {
  return post(`/v1/oadev/template-expansions/${enc(xid)}/start`, {});
}

export interface EnvAllocation { id: string; env_id: string; project_id: string; task_id: string | null; holder: string | null; status: string; note: string | null; allocated_by: string; allocated_at: string | null; expires_at: string | null; released_at: string | null; released_by: string | null; release_reason: string | null }
export interface Env { id: string; name: string; kind: string; location: string | null; ref: string | null; runbook_doc_id: string | null; capacity: number; in_use: number; status: string; note: string | null; updated_at: string | null; allocations: EnvAllocation[]; history?: EnvAllocation[] }
export function listEnvs(): Promise<{ envs: Env[]; kinds: string[]; can_manage: boolean }> {
  return transport.request(`/v1/oadev/envs?network=${net()}`);
}
export function getEnv(eid: string): Promise<{ env: Env; kinds: string[]; can_manage: boolean }> {
  return transport.request(`/v1/oadev/envs/${enc(eid)}?network=${net()}`);
}
export type EnvFields = { name?: string; kind?: string; location?: string; ref?: string; capacity?: number; note?: string };
export function createEnv(body: EnvFields): Promise<{ env: Env }> {
  return post('/v1/oadev/envs', body);
}
export function patchEnv(eid: string, body: EnvFields): Promise<{ env: Env }> {
  return send2(`/v1/oadev/envs/${enc(eid)}`, 'PATCH', body);
}
export function archiveEnv(eid: string) {
  return transport.request(`/v1/oadev/envs/${enc(eid)}?network=${net()}`, { method: 'DELETE' });
}
export function releaseAllocation(aid: string, reason?: string) {
  return post(`/v1/oadev/env-allocations/${enc(aid)}/release`, reason ? { reason } : {});
}

export interface SkillRow { id: string; name: string; title: string | null; description: string | null; when: string[]; on_map: boolean; phases: string[]; roles: string[]; tags: string[]; source_path: string; source_repo: string | null; current_version: number; status: string; version: number }
export function listSkills(q: { q?: string; on_map?: string } = {}): Promise<{ skills: SkillRow[]; total: number; can_manage: boolean }> {
  const p = new URLSearchParams({ network: ws(), limit: '500' });
  if (q.q) p.set('q', q.q);
  if (q.on_map) p.set('on_map', q.on_map);
  return transport.request(`/v1/oadev/skills?${p}`);
}
export function getSkill(sid: string): Promise<{ skill: SkillRow; versions: { version: number; source_commit: string | null; created_at: string | null }[]; can_manage: boolean }> {
  return transport.request(`/v1/oadev/skills/${enc(sid)}?network=${net()}`);
}
export function skillBody(sid: string): Promise<{ body: string; frontmatter: Record<string, unknown>; files: { path: string }[] }> {
  return transport.request(`/v1/oadev/skills/${enc(sid)}/body?network=${net()}`);
}
export function updateSkill(sid: string, body: { expected_version: number; phases?: string[]; roles?: string[]; tags?: string[] }): Promise<{ skill: SkillRow }> {
  return send2(`/v1/oadev/skills/${enc(sid)}`, 'PUT', body);
}
export function listSkillSyncs(): Promise<{ syncs: { id: string; source_repo: string | null; source_commit: string | null; actor: string; counts: Record<string, number> | null; created_at: string | null }[] }> {
  return transport.request(`/v1/oadev/skill-syncs?network=${net()}&limit=10`);
}

export interface Principal { id: string; name: string; token_prefix: string; scopes: string[]; agents: string[]; status: string; note: string | null; created_by: string; created_at: string | null; rotated_at: string | null; revoked_at: string | null; last_used_at: string | null }
export function listPrincipals(): Promise<{ principals: Principal[]; presets: Record<string, { agents: string[]; scopes: string[] }>; shared_token_uses: unknown }> {
  return transport.request(`/v1/oadev/principals?network=${net()}`);
}
export function issuePrincipal(body: { name: string; scopes?: string[]; agents?: string[]; note?: string }): Promise<{ principal: Principal; token: string }> {
  return post('/v1/oadev/principals', body);
}
export function rotatePrincipal(id: string): Promise<{ principal: Principal; token: string }> {
  return post(`/v1/oadev/principals/${enc(id)}/rotate`, {});
}
export function revokePrincipal(id: string) {
  return transport.request(`/v1/oadev/principals/${enc(id)}?network=${net()}`, { method: 'DELETE' });
}

// ---------------------------------------------------------------------------
// Setting a project up: channels and categories (E2E from project creation)
// ---------------------------------------------------------------------------
export function createProjectChannel(pid: string, body: { title: string; category_id?: string }): Promise<{ channel: { id: string; name: string; title: string; category_id: string | null } }> {
  return post(`/v1/projects/${enc(pid)}/channels/new`, body);
}
export function createCategory(pid: string, name: string) {
  return post(`/v1/projects/${enc(pid)}/categories`, { name });
}
export function renameCategory(pid: string, cid: string, name: string) {
  return send2(`/v1/projects/${enc(pid)}/categories/${enc(cid)}`, 'PATCH', { name });
}
export function deleteCategory(pid: string, cid: string) {
  return transport.request(`/v1/projects/${enc(pid)}/categories/${enc(cid)}?network=${net()}`, { method: 'DELETE' });
}
/** U16-2: the whole layout of a project's categories and channels at once (the server answers with the new sidebar). */
export function orderCategories(pid: string, body: { categories: { id: string; channels: string[] }[]; uncategorized?: string[] }): Promise<Sidebar> {
  return send2(`/v1/projects/${enc(pid)}/categories/order`, 'PUT', body) as Promise<Sidebar>;
}
export function moveChannel(pid: string, channelId: string, categoryId: string | null) {
  return send2(`/v1/projects/${enc(pid)}/channels/${enc(channelId)}/category`, 'PUT', { category_id: categoryId });
}

/** Register a document as a task's deliverable (prototype 5 doc-references, relation "deliverable"). */
export function addDeliverable(taskId: string, docId: string, note?: string) {
  return post('/v1/oadev/doc-references', { from_kind: 'task', from_id: taskId, to_doc: docId, relation: 'deliverable', ...(note ? { note } : {}) });
}

// ---------------------------------------------------------------------------
// U9: close / reopen / retrospective (A-1), member candidates (B-5)
// ---------------------------------------------------------------------------

export interface Period { from: string; to: string; days: number; tz?: string }
export function closeProject(pid: string, note?: string): Promise<{ project: { id: string; status: string }; open_tasks: number; archived_channels: number }> {
  return post(`/v1/projects/${enc(pid)}/close`, note ? { note } : {});
}
export function reopenProject(pid: string): Promise<{ project: { id: string; status: string }; restored_channels: number }> {
  return post(`/v1/projects/${enc(pid)}/reopen`, {});
}
export interface Retrospective {
  project: { id: string; name: string; status: string };
  period: { from: string; to: string; closed: boolean; days: number; closed_by: string | null; note: string | null };
  tasks: { total: number; by_status: Record<string, number> };
  phases: { phase: string; assignee: Assignee | null; status: string; tasks: number; done: number; work_hours: number | null }[];
  cycle: { median: number | null; p85: number | null; points: number };
  cost: { input_tokens: number; output_tokens: number; reported_usd: number | null };
  deliverables: { doc_id: string; title: string; version: number; task_id: string; task: string | null }[];
  audit: { by_action: Record<string, number>; total: number; events: { action: string; at: string | null; actor: string | null; target_kind: string; target_id: string | null }[] };
  memo: { doc_id: string; version: number; body: string; updated_at: string | null; updated_by: string | null } | null;
  memo_tag: string;
}
export function getRetrospective(pid: string): Promise<Retrospective> {
  return transport.request<Retrospective>(`/v1/projects/${enc(pid)}/retrospective?network=${net()}`);
}
export interface Candidate { kind: 'human' | 'agent'; ref: string; display_name: string; in_project: boolean; role?: string; connected?: boolean; last_seen?: string | null; agent_type?: string | null;
  /** online / offline (heartbeat) / external (resident outside, no heartbeat expected: bit) */
  presence?: 'online' | 'offline' | 'external';
  /** U13: the machine the agent runs on (upstream node); external = resident outside (bit), no machine */
  node_id?: string | null; node_name?: string | null; server_host?: string | null; external?: boolean }
export function getMemberCandidates(pid: string): Promise<{ people: Candidate[]; agents: Candidate[] }> {
  return transport.request(`/v1/projects/${enc(pid)}/member-candidates?network=${net()}`);
}

/** U13: an agent of the directory — which machine it runs on, its projects and its open tasks there. */
export interface DirectoryAgent {
  name: string; display_name: string; agent_type: string | null;
  presence: 'online' | 'offline' | 'external'; last_seen: string | null;
  model: string | null; working_dir: string | null; description: string | null;
  /** the machine (upstream "node"); none for an external resident agent (bit) */
  node_id: string | null; node_name: string | null; server_host: string | null; external: boolean;
  projects: { project_id: string; name: string; status: string; open_tasks: number }[];
  /** open tasks in active projects */
  open_tasks: number;
}
export interface DirectoryMachine {
  node_id: string; name: string | null; hostname: string | null; os: string | null; device_type: string | null;
  launcher_version: string | null; online: boolean; last_seen: string | null; agents: number;
}
export function getAgentDirectory(): Promise<{ agents: DirectoryAgent[]; machines: DirectoryMachine[] }> {
  return transport.request(`/v1/oadev/agents?network=${net()}`);
}

/** U10 H1: the workspace's agents as busy / idle / offline (the home's state orbs) */
export function getAgentPresence(): Promise<{ agents: { name: string; display_name: string; state: 'busy' | 'idle' | 'offline' | 'external' }[] }> {
  return transport.request(`/v1/oadev/agent-presence?network=${net()}`);
}

// ---- U19: the project's organisation chart
export interface OrgTemplateRole { key: string; name: string; phase: string; parent: string | null }
export interface OrgData {
  units: import('./u19').OrgUnit[];
  max_depth: number;
  phases: string[];
  can_edit: boolean;
  template: { key: string; units: OrgTemplateRole[]; applicable: boolean };
}
const orgPath = (pid: string) => `/v1/projects/${encodeURIComponent(pid)}/org`;
export function getOrg(pid: string): Promise<OrgData> {
  return transport.request<OrgData>(`${orgPath(pid)}?network=${net()}`);
}
export function createOrgUnit(pid: string, body: { name: string; handle?: string; parent_id?: string | null; phase?: string | null; member_id?: string }): Promise<OrgData> {
  return post<OrgData>(`${orgPath(pid)}/units`, body);
}
export function patchOrgUnit(pid: string, uid: string, body: { name?: string; handle?: string; parent_id?: string | null; position?: number; member_id?: string }): Promise<OrgData> {
  return transport.request<OrgData>(`${orgPath(pid)}/units/${encodeURIComponent(uid)}`, { method: 'PATCH', body: JSON.stringify({ network: ws(), ...body }) });
}
export function deleteOrgUnit(pid: string, uid: string): Promise<OrgData> {
  return transport.request<OrgData>(`${orgPath(pid)}/units/${encodeURIComponent(uid)}?network=${net()}`, { method: 'DELETE' });
}
export function applyOrgTemplate(pid: string, representatives: Record<string, string>): Promise<OrgData> {
  return post<OrgData>(`${orgPath(pid)}/template`, { representatives });
}
