'use client';

/**
 * S15 「エージェント」 — the agent directory (U13, Kie 2026-11-28 J1–J5).
 *
 * Every agent of the workspace the viewer may see, with the machine it runs on (J2: "machine" on screen,
 * "node" in the API), its connection, the projects it is in and its open tasks there. Selecting a row opens
 * the profile on the right (B2: opens with a selection): model and working folder (J4), its projects, and
 * 「プロジェクトへ追加」 through the existing add-member API. Machines are not managed here: pairing and
 * removing stay in the devices settings (U12), linked from here only (J3). No remote agent creation (J5).
 */
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Plus } from 'lucide-react';
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog';
import { addMember, getAgentDirectory, type DirectoryAgent, type DirectoryMachine } from '@/lib/oadev-ui/client';
import { ot, type OtKey } from '@/lib/oadev-ui/i18n';
import { qk } from '@/lib/oadev-ui/keys';
import { paths } from '@/lib/oadev-ui/routes';
import { age } from '@/lib/oadev-ui/tasks';
import { addableProjects, groupByMachine, machineLabel } from '@/lib/oadev-ui/u13';
import { useShell } from './shell-context';
import { useProjects } from './queries';
import { Skel } from './skel';
import { errorText } from './task-actions';

const PRESENCE_LABEL: Record<DirectoryAgent['presence'], OtKey> = { online: 'team.connected', offline: 'team.offline', external: 'team.external' };

/** The directory, re-read every 30 s: a machine or an agent counts as 未接続 once its heartbeat is older than 60 s (server rule). */
export function useAgentDirectory() {
  const { scope } = useShell();
  return useQuery({ queryKey: qk.agents(scope), queryFn: getAgentDirectory, refetchInterval: 30_000 });
}

function State({ a }: { a: DirectoryAgent }) {
  return <span className={`oaui-presence ${a.presence}`} data-agent-presence={a.presence}>{ot(PRESENCE_LABEL[a.presence])}</span>;
}

function Row({ a, sel, onPick }: { a: DirectoryAgent; sel: boolean; onPick: () => void }) {
  const active = a.projects.filter((p) => p.status === 'active');
  const m = machineLabel(a);
  return (
    <tr className={sel ? 'sel' : ''} data-agent-row={a.name} onClick={onPick} tabIndex={0}
      onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onPick(); } }}>
      <td>{a.display_name}{a.display_name !== a.name && <span className="oaui-muted">（{a.name}）</span>}</td>
      <td><State a={a} /></td>
      <td data-agent-machine={m ?? ''}>{m ?? <span className="oaui-muted">{ot('agents.none')}</span>}</td>
      <td className="oaui-mono">{a.agent_type || '—'}</td>
      <td className="oaui-ellipsis" title={active.map((p) => p.name).join('、')}>{active.length ? active.map((p) => p.name).join('、') : <span className="oaui-muted">{ot('agents.none')}</span>}</td>
      <td className="oaui-mono num" data-agent-open={a.open_tasks}>{a.open_tasks}</td>
      <td className="oaui-mono">{a.external ? '—' : age(a.last_seen) || '—'}</td>
    </tr>
  );
}

export function AgentsScreen() {
  const { ws } = useShell();
  const router = useRouter();
  const params = useSearchParams();
  const sel = params.get('sel') ?? undefined;
  const by = params.get('by') === 'machine' ? 'machine' : 'list';
  const grow = params.get('grow') === '1';
  const dir = useAgentDirectory();
  const agents = dir.data?.agents ?? [];
  const go = (q: { sel?: string; by?: string; grow?: string }) => router.replace(paths.agents(ws, { sel, by, ...q }), { scroll: false });
  const growLink = <button className="oaui-link" data-grow-open onClick={() => go({ grow: '1' })}>{ot('grow.open')}</button>;
  const head = (
    <thead><tr>
      <th>{ot('agents.name')}</th><th>{ot('agents.state')}</th><th>{ot('agents.machine')}</th><th>{ot('agents.type')}</th>
      <th>{ot('agents.projects')}</th><th className="num">{ot('agents.openTasks')}</th><th>{ot('agents.lastSeen')}</th>
    </tr></thead>
  );
  const row = (a: DirectoryAgent) => <Row key={a.name} a={a} sel={sel === a.name} onPick={() => go({ sel: a.name })} />;
  return (
    <div className="oaui-screen" data-agents={by}>
      <div className="oaui-center-head">
        <span>{ot('screen.agents')}</span>
        <div className="oaui-subtabs" role="tablist" aria-label={ot('agents.groupView')}>
          {(['list', 'machine'] as const).map((t) => (
            <button key={t} role="tab" aria-selected={by === t} className={by === t ? 'on' : ''} data-agents-view={t}
              onClick={() => go({ by: t })}>{ot(t === 'list' ? 'agents.list' : 'agents.byMachine')}</button>
          ))}
        </div>
        <button className="oaui-btn oaui-head-btn oaui-head-end" data-grow-head onClick={() => go({ grow: '1' })}><Plus size={14} />{ot('grow.title')}</button>
        <Link className="oaui-link oaui-head-link" href={paths.settings(ws, 'devices', { from: paths.agents(ws) })} data-devices-link>{ot('agents.devices')}</Link>
      </div>
      {dir.isLoading ? <div className="oaui-agents"><Skel w="100%" h="8em" block /></div> : agents.length === 0 ? (
        <div className="oaui-agents"><p className="oaui-empty" data-agents-empty>{ot('agents.empty')}</p><p>{growLink}</p></div>
      ) : (
        <div className="oaui-agents">
          <table className="oaui-table" data-agents-table>
            {head}
            {by === 'list' ? <tbody>{agents.map(row)}</tbody> : groupByMachine(agents, dir.data?.machines ?? []).map((g) => (
              <tbody key={g.key} data-machine-group={g.machine ? g.title : g.key}>
                <tr className="oaui-group-row">
                  <th colSpan={7}>
                    {g.title}
                    {g.machine && (
                      <span className={`oaui-presence ${g.machine.online ? 'online' : 'offline'}`} data-machine-online={g.machine.online}>
                        {ot(g.machine.online ? 'agents.machineOnline' : 'agents.machineOffline')}
                      </span>
                    )}
                    {g.machine?.hostname && g.machine.hostname !== g.title && <span className="oaui-muted oaui-mono">{g.machine.hostname}</span>}
                    <span className="oaui-muted">{ot('agents.machineCount', { n: g.agents.length })}</span>
                  </th>
                </tr>
                {g.agents.map(row)}
              </tbody>
            ))}
          </table>
          <p className="oaui-agents-foot">{growLink}</p>
        </div>
      )}
      {grow && <GrowDialog machines={dir.data?.machines ?? []} onClose={() => go({ grow: undefined })} />}
    </div>
  );
}

/**
 * U13-4 「エージェントを増やす」: a guide, not a setup (J3, J5). A new machine: the steps and the way to the devices
 * settings, where the pairing code is made (U12). A machine already connected: agents are added in that machine's app.
 */
function GrowDialog({ machines, onClose }: { machines: DirectoryMachine[]; onClose: () => void }) {
  const { ws } = useShell();
  const [pick, setPick] = useState(machines[0]?.node_id ?? '');
  const m = machines.find((x) => x.node_id === pick);
  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className="oaui oaui-dialog oaui-grow" data-dialog="grow">
        <DialogTitle>{ot('grow.title')}</DialogTitle>
        <section data-grow="new">
          <h3 className="oaui-cat">{ot('grow.new')}</h3>
          <ol className="oaui-grow-steps">
            <li>{ot('grow.new1')}</li><li>{ot('grow.new2')}</li><li>{ot('grow.new3')}</li>
          </ol>
          <Link className="oaui-btn small" href={paths.settings(ws, 'devices', { from: paths.agents(ws) })} data-grow-devices>{ot('grow.toDevices')}</Link>
        </section>
        <section data-grow="existing">
          <h3 className="oaui-cat">{ot('grow.existing')}</h3>
          <p className="oaui-muted">{ot('grow.existingHint')}</p>
          {machines.length === 0 ? <p className="oaui-muted" data-grow-none>{ot('grow.noMachines')}</p> : (
            <>
              <label className="oaui-field">{ot('grow.pickMachine')}
                <select className="oaui-select" value={pick} onChange={(e) => setPick(e.target.value)} name="machine" data-grow-machine>
                  {machines.map((x) => <option key={x.node_id} value={x.node_id}>{x.name || x.hostname}（{ot(x.online ? 'agents.machineOnline' : 'agents.machineOffline')}）</option>)}
                </select>
              </label>
              {m && <p data-grow-on={m.name || m.hostname || ''}>{ot('grow.onMachine', { machine: m.name || m.hostname || '' })}</p>}
              {m && !m.online && <p className="oaui-warn" data-grow-offline>{ot('grow.machineOffline')}</p>}
            </>
          )}
        </section>
        <p className="oaui-muted oaui-small">{ot('grow.note')}</p>
        <div className="oaui-dialog-foot"><button className="oaui-btn" onClick={onClose}>{ot('grow.close')}</button></div>
      </DialogContent>
    </Dialog>
  );
}

/** Right panel: the selected agent's profile (J4: model, working folder, projects, open tasks) and 「プロジェクトへ追加」. */
export function AgentPanel() {
  const { ws, scope } = useShell();
  const qc = useQueryClient();
  const sel = useSearchParams().get('sel');
  const dir = useAgentDirectory();
  const projects = useProjects().data ?? [];
  const [to, setTo] = useState('');
  const [busy, setBusy] = useState(false);
  const a = dir.data?.agents.find((x) => x.name === sel);
  if (!a) return <div className="oaui-panel-body">{dir.isLoading ? <div className="oaui-skeleton" /> : <p className="oaui-muted">{ot('agents.notFound')}</p>}</div>;
  const machine = dir.data?.machines.find((m) => m.node_id === a.node_id);
  const addable = addableProjects(projects, a);
  const target = addable.find((p) => p.id === to);
  const add = async () => {
    if (!target || busy) return;
    setBusy(true);
    try {
      await addMember(target.id, { kind: 'agent', ref: a.name });
      toast.success(ot('agents.added', { project: target.name }));
      setTo('');
      await Promise.all([qc.invalidateQueries({ queryKey: qk.agents(scope) }), qc.invalidateQueries({ queryKey: qk.project(scope, target.id) })]);
    } catch (e) { toast.error(ot('dialog.failed', { why: errorText(e) })); } finally { setBusy(false); }
  };
  return (
    <div className="oaui-panel-body" data-agent-panel={a.name}>
      <p className="oaui-panel-title">{a.display_name}</p>
      {a.description && <p className="oaui-muted">{a.description}</p>}
      <h3 className="oaui-cat">{ot('agents.profile')}</h3>
      <table className="oaui-table oaui-kv">
        <tbody>
          <tr><th>{ot('agents.state')}</th><td><State a={a} /></td></tr>
          <tr><th>{ot('agents.machine')}</th><td data-panel-machine>{machineLabel(a) ?? '—'}
            {machine && <span className={`oaui-presence ${machine.online ? 'online' : 'offline'}`}>{ot(machine.online ? 'agents.machineOnline' : 'agents.machineOffline')}</span>}</td></tr>
          {a.server_host && <tr><th>{ot('agents.host')}</th><td className="oaui-mono">{a.server_host}</td></tr>}
          <tr><th>{ot('agents.type')}</th><td className="oaui-mono">{a.agent_type || '—'}</td></tr>
          <tr><th>{ot('agents.model')}</th><td className="oaui-mono" data-panel-model>{a.model || '—'}</td></tr>
          <tr><th>{ot('agents.workingDir')}</th><td className="oaui-mono oaui-break" data-panel-dir>{a.working_dir || '—'}</td></tr>
          {!a.external && <tr><th>{ot('agents.lastSeen')}</th><td className="oaui-mono">{age(a.last_seen) || '—'}</td></tr>}
        </tbody>
      </table>
      <h3 className="oaui-cat">{ot('agents.projects')}</h3>
      {a.projects.length === 0 ? <p className="oaui-muted">{ot('agents.noProjects')}</p> : (
        <ul data-panel-projects>
          {a.projects.map((p) => (
            <li key={p.project_id}>
              <Link className="oaui-item" href={paths.team(ws, p.project_id)} data-panel-project={p.project_id}>
                <span className="oaui-ellipsis">{p.name}</span>
                {p.status !== 'active' && <span className="oaui-chip">{p.status}</span>}
                {p.open_tasks > 0 && <span className="oaui-count">{ot('agents.openIn', { n: p.open_tasks })}</span>}
              </Link>
            </li>
          ))}
        </ul>
      )}
      <h3 className="oaui-cat">{ot('agents.addTo')}</h3>
      {addable.length === 0 ? <p className="oaui-muted" data-add-none>{ot('agents.allIn')}</p> : (
        <div className="oaui-panel-actions oaui-agent-add" data-add-to>
          <select className="oaui-select" value={to} onChange={(e) => setTo(e.target.value)} aria-label={ot('agents.pickProject')} name="project" data-add-project>
            <option value="">{ot('agents.pickProject')}…</option>
            {addable.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
          <button className="oaui-btn small" disabled={busy || !target} onClick={add} data-add-submit>{ot('team.add')}</button>
        </div>
      )}
      {target && a.presence === 'offline' && <p className="oaui-warn" data-offline-note>{ot('agents.offlineAdd')}</p>}
      {target && a.presence === 'external' && <p className="oaui-muted" data-external-note>{ot('team.externalAdd')}</p>}
      <p className="oaui-muted oaui-small">{ot('agents.devicesHint')} <Link className="oaui-link" href={paths.settings(ws, 'devices', { from: paths.agents(ws, { sel: a.name }) })}>{ot('agents.devices')}</Link></p>
    </div>
  );
}
