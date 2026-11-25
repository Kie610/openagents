/**
 * OAdev fork — client for /v1/projects (prototype 1).
 *
 * Reuses the shared workspaceApi transport (token + bearer headers, 401
 * refresh) without editing lib/api.ts: its `request` is TypeScript-private
 * only, so it is borrowed here to keep upstream merges conflict-free.
 */
import { ApiError, workspaceApi } from '@/lib/api';

type Transport = { request<U>(path: string, options?: RequestInit): Promise<U> };

function request<T>(path: string, options?: RequestInit): Promise<T> {
  return (workspaceApi as unknown as Transport).request<T>(path, options);
}

export type ProjectStatus = 'active' | 'archived';
export type ProjectRole = 'owner' | 'member';

export interface ProjectMember {
  id: string;
  kind: 'human' | 'agent';
  ref: string;
  role: ProjectRole;
  user_id?: string;
  email?: string | null;
  display_name?: string | null;
  agent_name?: string;
}

export interface ProjectChannel {
  id: string;
  name: string;
  title: string | null;
  is_channel: boolean;
  visibility: string | null;
  status: string;
}

export interface ProjectBrief {
  channel: string;
  objective?: string | null;
  owner?: string | null;
  latest_result?: string | null;
  open_questions?: string[];
  next_step?: string | null;
  updated_at?: string | null;
}

export interface ProjectSummary {
  id: string;
  name: string;
  code_location: string | null;
  status: ProjectStatus;
  brief_channel: string | null;
  created_by: string | null;
  created_at: string | null;
  updated_at: string | null;
  can_edit: boolean;
  member_count?: number;
  channel_count?: number;
}

export interface ProjectDetail extends ProjectSummary {
  members: ProjectMember[];
  channels: ProjectChannel[];
  brief: ProjectBrief | null;
}

export interface ProjectPatch {
  name?: string;
  code_location?: string;
  brief_channel?: string;
  status?: ProjectStatus;
}

const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

export function createProjectsApi(network: string) {
  const q = `network=${encodeURIComponent(network)}`;
  const base = (id: string) => `/v1/projects/${encodeURIComponent(id)}`;
  return {
    async list(): Promise<ProjectSummary[]> {
      const data = await request<{ projects: ProjectSummary[] }>(`/v1/projects?${q}`);
      return data.projects;
    },
    create(name: string, codeLocation?: string): Promise<ProjectDetail> {
      return request(`/v1/projects`, json('POST', { network, name, code_location: codeLocation || null }));
    },
    get(id: string): Promise<ProjectDetail> {
      return request(`${base(id)}?${q}`);
    },
    update(id: string, patch: ProjectPatch): Promise<ProjectDetail> {
      return request(base(id), json('PATCH', { network, ...patch }));
    },
    addMember(id: string, kind: 'human' | 'agent', ref: string, role: ProjectRole = 'member'): Promise<ProjectDetail> {
      return request(`${base(id)}/members`, json('POST', { network, kind, ref, role }));
    },
    removeMember(id: string, kind: 'human' | 'agent', ref: string): Promise<ProjectDetail> {
      return request(`${base(id)}/members/${kind}/${encodeURIComponent(ref)}?${q}`, { method: 'DELETE' });
    },
    linkChannel(id: string, channel: string): Promise<ProjectDetail> {
      return request(`${base(id)}/channels`, json('POST', { network, channel }));
    },
    unlinkChannel(id: string, channel: string): Promise<ProjectDetail> {
      return request(`${base(id)}/channels/${encodeURIComponent(channel)}?${q}`, { method: 'DELETE' });
    },

    // Prototype 2: assignments (one assignee per phase, with an acceptance state).
    listAssignments(id: string): Promise<AssignmentTable> {
      return request(`${base(id)}/assignments?${q}`);
    },
    createAssignment(id: string, phase: string, memberId: string, note?: string): Promise<AssignmentTable> {
      return request(`${base(id)}/assignments`, json('POST', { network, phase, member_id: memberId, note: note || null }));
    },
    updateAssignment(id: string, assignmentId: string, patch: { member_id?: string; note?: string }): Promise<AssignmentTable> {
      return request(`${base(id)}/assignments/${encodeURIComponent(assignmentId)}`, json('PATCH', { network, ...patch }));
    },
    actOnAssignment(id: string, assignmentId: string, action: AssignmentTransition, reason?: string): Promise<AssignmentTable> {
      return request(`${base(id)}/assignments/${encodeURIComponent(assignmentId)}/${action}`,
        json('POST', { network, reason: reason || null }));
    },
    deleteAssignment(id: string, assignmentId: string): Promise<AssignmentTable> {
      return request(`${base(id)}/assignments/${encodeURIComponent(assignmentId)}?${q}`, { method: 'DELETE' });
    },

    // Prototype 4: tasks (same state machine as assignments).
    listTasks(id: string, filters: { status?: string; phase?: string; assignee?: string; stalled?: boolean;
      sort?: 'created' | 'stalled'; limit?: number; offset?: number } = {}): Promise<TaskPage> {
      const params = new URLSearchParams({ network });
      for (const [k, v] of Object.entries(filters)) if (v !== undefined && v !== '') params.set(k, String(v));
      return request(`${base(id)}/tasks?${params}`);
    },
    createTask(id: string, task: { title: string; member_id: string; phase?: string; note?: string; channel?: string }):
      Promise<{ task: ProjectTask }> {
      return request(`${base(id)}/tasks`, json('POST', { network, ...task }));
    },
    actOnTask(id: string, taskId: string, action: AssignmentTransition, reason?: string): Promise<{ task: ProjectTask }> {
      return request(`${base(id)}/tasks/${encodeURIComponent(taskId)}/${action}`, json('POST', { network, reason: reason || null }));
    },
    deleteTask(id: string, taskId: string): Promise<{ deleted: string }> {
      return request(`${base(id)}/tasks/${encodeURIComponent(taskId)}?${q}`, { method: 'DELETE' });
    },
  };
}

export type AssignmentStatus = 'requested' | 'accepted' | 'declined' | 'in_progress' | 'done';
export type AssignmentTransition = 'accept' | 'decline' | 'start' | 'complete' | 'rerequest' | 'reopen';
/** What the caller may do on a row, decided by the server. */
export type AssignmentAction = AssignmentTransition | 'reassign' | 'edit_note' | 'delete';

export interface Assignment {
  id: string;
  phase: string;
  status: AssignmentStatus;
  assignee: {
    member_id: string;
    kind: 'human' | 'agent';
    ref: string;
    display_name: string | null;
    agent_type: string | null;
    /** WorkspaceMember.model; null means the agent's CLI runs its own default. */
    model: string | null;
    removed: boolean;
  };
  note: string | null;
  decline_reason: string | null;
  requested_at: string | null;
  responded_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  last_transition_at: string | null;
  updated_at: string | null;
  /** Prototype 3: past its stall threshold (requested/accepted 24h, in_progress 72h). */
  stalled: boolean;
  remind_count: number;
  last_reminded_at: string | null;
  escalated_at: string | null;
  actions: AssignmentAction[];
}

export interface AssignmentTable {
  phases: string[];
  assignments: Assignment[];
}

/** The backend's `message` from a failed call, if any. */
export function apiErrorMessage(e: unknown): string | null {
  return e instanceof ApiError && e.serverMessage ? e.serverMessage : null;
}

export interface ProjectTask extends Omit<Assignment, 'phase' | 'assignee'> {
  project_id: string;
  project_name: string;
  title: string;
  phase: string | null;
  channel: string | null;
  /** null when unassigned; ref keeps the former assignee's label after they left. */
  assignee: Assignment['assignee'] | (Omit<Assignment['assignee'], 'member_id' | 'kind'> & { member_id: null; kind: null }) | null;
  created_by: string | null;
  created_at: string | null;
}

export interface TaskPage {
  tasks: ProjectTask[];
  total: number;
  phases: string[];
  statuses: AssignmentStatus[];
}
