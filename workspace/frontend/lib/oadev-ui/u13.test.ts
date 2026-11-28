import { describe, expect, it } from 'vitest';
import type { DirectoryAgent, DirectoryMachine } from './client';
import { parseScreen, paths } from './routes';
import { hasPanel } from './panel';
import { addableProjects, agentWithMachine, groupByMachine, machineLabel, pickerSuffix } from './u13';

const agent = (name: string, o: Partial<DirectoryAgent> = {}): DirectoryAgent => ({
  name, display_name: name, agent_type: 'claude', presence: 'online', last_seen: null, model: null, working_dir: null, description: null,
  node_id: null, node_name: null, server_host: null, external: false, projects: [], open_tasks: 0, ...o,
});
const machine = (id: string, name: string, online = true): DirectoryMachine => ({
  node_id: id, name, hostname: null, os: 'win32', device_type: null, launcher_version: null, online, last_seen: null, agents: 1,
});

describe('U13 agent directory', () => {
  it('has its own URL under the workspace, with a selection panel', () => {
    expect(paths.agents('ws1')).toBe('/w/ws1/agents');
    expect(paths.agents('ws1', { sel: 'a b', by: 'machine' })).toBe('/w/ws1/agents?sel=a+b&by=machine');
    expect(paths.agents('ws1', { by: 'list' })).toBe('/w/ws1/agents');
    expect(paths.agents('ws1', { grow: '1' })).toBe('/w/ws1/agents?grow=1');   // U13-4: the guide reopens on reload
    expect(parseScreen('/w/ws1/agents')).toEqual({ kind: 'agents', ws: 'ws1' });
    expect(hasPanel('agents')).toBe(false);
    expect(hasPanel('agents', true)).toBe(true);
  });

  it('names the machine, or 外部・常駐 for a resident agent outside', () => {
    expect(machineLabel({ node_name: 'KieDesktop' })).toBe('KieDesktop');
    expect(machineLabel({ external: true, node_name: null })).toBe('外部・常駐');
    expect(machineLabel({ presence: 'external' })).toBe('外部・常駐');
    expect(machineLabel({ node_name: null })).toBeNull();
    expect(agentWithMachine('claude_migration_research', { node_name: 'KieDesktop' })).toBe('claude_migration_research（KieDesktop）');
    expect(agentWithMachine('bit', { external: true })).toBe('bit（外部・常駐）');
    expect(agentWithMachine('x', {})).toBe('x');
  });

  it('says the machine in the member picker next to the connection, without repeating 外部・常駐', () => {
    expect(pickerSuffix({ node_name: 'KieDesktop', presence: 'offline' }, '未接続')).toBe('KieDesktop・未接続');
    expect(pickerSuffix({ external: true, presence: 'external' }, '外部・常駐')).toBe('外部・常駐');
    expect(pickerSuffix({ node_name: null, presence: 'online' }, '接続中')).toBe('接続中');
  });

  it('groups by machine: machines in order, then external, then unknown; empty groups dropped', () => {
    const g = groupByMachine(
      [agent('a', { node_id: 'n2' }), agent('bit', { external: true, presence: 'external' }), agent('b', { node_id: 'n1' }), agent('c', { node_id: 'gone' }), agent('d', { node_id: 'n1' })],
      [machine('n1', 'NucBoxG5'), machine('n2', 'KieDesktop', false), machine('n3', 'Spare')],
    );
    expect(g.map((x) => [x.title, x.agents.map((a) => a.name)])).toEqual([
      ['NucBoxG5', ['b', 'd']], ['KieDesktop', ['a']], ['外部・常駐', ['bit']], ['マシン不明', ['c']],
    ]);
  });

  it('offers only active projects the agent is not in', () => {
    const ps = [{ id: 'p1', status: 'active' }, { id: 'p2', status: 'active' }, { id: 'p3', status: 'archived' }];
    expect(addableProjects(ps, { projects: [{ project_id: 'p1', name: 'x', status: 'active', open_tasks: 0 }] }).map((p) => p.id)).toEqual(['p2']);
  });
});
