/**
 * OAdev new UI — U13 agent management (Kie 2026-11-28 J1–J5): which agent, on which machine, in which projects.
 * "Machine" is the screen's word (J2); the API keeps the upstream "node".
 */
import type { DirectoryAgent, DirectoryMachine } from './client';
import { ot } from './i18n';

/** What the machine column says: the machine's name, 外部・常駐 for a resident agent outside (bit), or null when unknown. */
export function machineLabel(a: { external?: boolean; node_name?: string | null; presence?: string }): string | null {
  if (a.external || a.presence === 'external') return ot('team.external');
  return a.node_name || null;
}

/** The picker's text for an agent: 「name（KieDesktop）」, 「name（外部・常駐）」, or the bare name when the machine is unknown. */
export function agentWithMachine(name: string, a: { external?: boolean; node_name?: string | null; presence?: string }): string {
  const m = machineLabel(a);
  return m ? `${name}（${m}）` : name;
}

/**
 * The member picker's parenthesis (B-5 + U13): 「KieDesktop・未接続」, or just 「外部・常駐」 for a resident agent outside
 * (its machine column already says so), or the connection alone when the machine is unknown.
 */
export function pickerSuffix(a: { external?: boolean; node_name?: string | null; presence?: string }, presenceText: string): string {
  const m = machineLabel(a);
  if (a.external || a.presence === 'external') return m as string;
  return m ? `${m}・${presenceText}` : presenceText;
}

export interface MachineGroup {
  key: string;
  /** null for the two groups that are not a machine (external, unknown) */
  machine: DirectoryMachine | null;
  title: string;
  agents: DirectoryAgent[];
}

/** The by-machine view: connected machines first (the API's order), then resident agents outside, then agents with no known machine. */
export function groupByMachine(agents: DirectoryAgent[], machines: DirectoryMachine[]): MachineGroup[] {
  const groups: MachineGroup[] = machines.map((m) => ({ key: m.node_id, machine: m, title: m.name || m.hostname || m.node_id, agents: [] }));
  const byId = new Map(groups.map((g) => [g.key, g] as const));
  const external: MachineGroup = { key: 'external', machine: null, title: ot('team.external'), agents: [] };
  const unknown: MachineGroup = { key: 'unknown', machine: null, title: ot('agents.noMachine'), agents: [] };
  for (const a of agents) {
    if (a.external) external.agents.push(a);
    else (a.node_id && byId.get(a.node_id) || unknown).agents.push(a);
  }
  return [...groups, external, unknown].filter((g) => g.agents.length > 0);
}

/** Projects an agent can still be added to: active ones it is not in yet. */
export function addableProjects<P extends { id: string; status: string }>(projects: P[], agent: Pick<DirectoryAgent, 'projects'>): P[] {
  const inside = new Set(agent.projects.map((p) => p.project_id));
  return projects.filter((p) => p.status === 'active' && !inside.has(p.id));
}
