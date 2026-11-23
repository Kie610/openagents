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
  };
}

/** The backend's `message` from a failed call, if any. */
export function apiErrorMessage(e: unknown): string | null {
  return e instanceof ApiError && e.serverMessage ? e.serverMessage : null;
}
