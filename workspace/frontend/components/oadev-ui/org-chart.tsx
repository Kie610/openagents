'use client';

/**
 * U19 (Kie 2026-11-29): the project's organisation chart — roles in a tree, each with its representative.
 * A role bound to a phase follows that phase's assignment (changed in the assignment table); others name their
 * representative here. `@<handle>` reaches the representative only. An empty project starts from the default shape.
 */
import { useMemo, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Bot, Plus, User } from 'lucide-react';
import {
  applyOrgTemplate, createOrgUnit, deleteOrgUnit, getOrg, patchOrgUnit, type Member, type OrgData,
} from '@/lib/oadev-ui/client';
import { ot, type OtKey } from '@/lib/oadev-ui/i18n';
import { qk } from '@/lib/oadev-ui/keys';
import { label } from '@/lib/oadev-ui/tasks';
import { buildTree, canMoveUnder, ORG_MAX_DEPTH, validHandle, type OrgNode, type OrgUnit } from '@/lib/oadev-ui/u19';
import { useShell } from './shell-context';
import { useProjectDetail } from './queries';
import { errorText } from './task-actions';

export function useOrg(pid?: string) {
  const { scope } = useShell();
  return useQuery({ queryKey: [...qk.project(scope, pid ?? ''), 'org'], queryFn: () => getOrg(pid!), enabled: !!pid, staleTime: 15_000 });
}

const memberName = (m: Member) => m.display_name || m.ref;

export function OrgChart({ pid }: { pid: string }) {
  const { scope } = useShell();
  const qc = useQueryClient();
  const org = useOrg(pid);
  const members = useProjectDetail(pid).data?.members ?? [];
  const [sel, setSel] = useState<string | null>(null);
  const [adding, setAdding] = useState<{ parent: string | null } | null>(null);
  const [templating, setTemplating] = useState(false);
  const tree = useMemo(() => buildTree(org.data?.units ?? []), [org.data]);
  const done = (d: OrgData) => { qc.setQueryData([...qk.project(scope, pid), 'org'], d); };
  if (org.isLoading) return <div className="oaui-skeleton" />;
  const data = org.data;
  if (!data) return null;
  const units = data.units;
  const canEdit = data.can_edit;
  const chosen = units.find((u) => u.id === sel) ?? null;
  return (
    <div className="oaui-org" data-org>
      <div className="oaui-org-head">
        <h3 className="oaui-cat">{ot('org.chart')}</h3>
        {canEdit && units.length > 0 && <button className="oaui-link" data-org-add onClick={() => { setAdding({ parent: null }); setSel(null); }}><Plus size={12} />{ot('org.addRole')}</button>}
      </div>
      {units.length === 0 && (
        <div className="oaui-org-empty" data-org-empty>
          <p className="oaui-muted">{ot('org.empty')}</p>
          {canEdit && data.template.applicable && !templating && <button className="oaui-btn" data-org-template onClick={() => setTemplating(true)}>{ot('org.applyTemplate')}</button>}
        </div>
      )}
      {templating && <TemplateForm pid={pid} data={data} members={members} onDone={(d) => { done(d); setTemplating(false); }} onClose={() => setTemplating(false)} />}
      {tree.length > 0 && (
        <div className="oaui-org-scroll">
          <ul className="oaui-org-tree" role="tree" aria-label={ot('org.chart')}>
            {tree.map((n) => <OrgBranch key={n.id} n={n} sel={sel} onSel={(id) => { setSel(id === sel ? null : id); setAdding(null); }} />)}
          </ul>
        </div>
      )}
      {adding && canEdit && (
        <UnitForm pid={pid} units={units} members={members} phases={data.phases} parent={adding.parent}
          onDone={(d) => { done(d); setAdding(null); }} onClose={() => setAdding(null)} />
      )}
      {chosen && !adding && (
        <UnitEditor key={chosen.id} pid={pid} unit={chosen} units={units} members={members} canEdit={canEdit}
          onDone={(d) => { done(d); if (!d.units.some((u) => u.id === chosen.id)) setSel(null); }}
          onAddUnder={() => setAdding({ parent: chosen.id })} />
      )}
    </div>
  );
}

function OrgBranch({ n, sel, onSel }: { n: OrgNode; sel: string | null; onSel: (id: string) => void }) {
  const rep = n.representative;
  return (
    <li role="treeitem" aria-expanded={n.children.length ? true : undefined} aria-selected={sel === n.id}>
      <button type="button" className={`oaui-org-node${sel === n.id ? ' sel' : ''}${rep ? '' : ' warn'}`} onClick={() => onSel(n.id)}
        data-org-unit={n.name} data-depth={n.depth}>
        <span className="oaui-org-name">{n.name}</span>
        <span className="oaui-mono oaui-muted oaui-small">@{n.handle}</span>
        <span className="oaui-org-rep" data-org-rep={rep?.ref ?? ''}>
          {rep ? (rep.kind === 'agent' ? <Bot size={12} aria-hidden /> : <User size={12} aria-hidden />) : null}
          {rep ? rep.label || rep.ref : <span className="oaui-warn">{ot('org.noRep')}</span>}
        </span>
        {n.phase && <span className="oaui-chip small" data-org-phase={n.phase}>{ot(`phase.${n.phase}` as OtKey)}{n.assignment_status ? `・${label('status', n.assignment_status)}` : ''}</span>}
      </button>
      {n.children.length > 0 && (
        <ul role="group">{n.children.map((c) => <OrgBranch key={c.id} n={c} sel={sel} onSel={onSel} />)}</ul>
      )}
    </li>
  );
}

function MemberSelect({ members, value, onChange, name, disabled }: { members: Member[]; value: string; onChange: (v: string) => void; name: string; disabled?: boolean }) {
  return (
    <select className="oaui-select" value={value} onChange={(e) => onChange(e.target.value)} name={name} disabled={disabled}>
      <option value="">—</option>
      {members.map((m) => <option key={m.id} value={m.id}>{memberName(m)}{m.kind === 'agent' ? '' : `（${ot('team.human')}）`}</option>)}
    </select>
  );
}

function TemplateForm({ pid, data, members, onDone, onClose }: { pid: string; data: OrgData; members: Member[]; onDone: (d: OrgData) => void; onClose: () => void }) {
  const { me } = useShell();
  const mine = members.find((m) => m.kind === 'human' && me.email && m.ref?.toLowerCase() === me.email.toLowerCase());
  const [reps, setReps] = useState<Record<string, string>>(() => Object.fromEntries(data.template.units.map((t) => [t.key, mine?.id ?? ''])));
  const [busy, setBusy] = useState(false);
  const ready = data.template.units.every((t) => reps[t.key]);
  const submit = async () => {
    if (!ready || busy) return;
    setBusy(true);
    try { onDone(await applyOrgTemplate(pid, reps)); } catch (e) { toast.error(ot('dialog.failed', { why: errorText(e) })); } finally { setBusy(false); }
  };
  return (
    <div className="oaui-editor" data-org-template-form>
      <p className="oaui-panel-title">{ot('org.templateTitle')}</p>
      <p className="oaui-muted oaui-small">{ot('org.templateHint')}</p>
      {data.template.units.map((t) => (
        <label key={t.key} className="oaui-field" data-template-role={t.key}>
          {t.name}<span className="oaui-muted oaui-small">（{ot(`phase.${t.phase}` as OtKey)}）</span>
          <MemberSelect members={members} value={reps[t.key] ?? ''} name={`rep-${t.key}`} onChange={(v) => setReps((r) => ({ ...r, [t.key]: v }))} />
        </label>
      ))}
      <div className="oaui-dialog-foot">
        <button className="oaui-link" onClick={onClose}>{ot('dialog.cancel')}</button>
        <button className="oaui-btn" disabled={busy || !ready} onClick={submit} data-submit>{ot('org.applyTemplate')}</button>
      </div>
    </div>
  );
}

function UnitForm({ pid, units, members, phases, parent, onDone, onClose }: {
  pid: string; units: OrgUnit[]; members: Member[]; phases: string[]; parent: string | null; onDone: (d: OrgData) => void; onClose: () => void;
}) {
  const [name, setName] = useState('');
  const [handle, setHandle] = useState('');
  const [phase, setPhase] = useState('');
  const [rep, setRep] = useState('');
  const [busy, setBusy] = useState(false);
  const free = phases.filter((p) => !units.some((u) => u.phase === p));
  const h = (handle || name).trim();
  const ok = !!name.trim() && validHandle(h) && !!rep;
  const parentName = parent ? units.find((u) => u.id === parent)?.name : null;
  const submit = async () => {
    if (!ok || busy) return;
    setBusy(true);
    try {
      onDone(await createOrgUnit(pid, { name: name.trim(), handle: handle.trim() || undefined, parent_id: parent, phase: phase || null, member_id: rep }));
    } catch (e) { toast.error(ot('dialog.failed', { why: errorText(e) })); } finally { setBusy(false); }
  };
  return (
    <div className="oaui-editor" data-org-unit-form>
      <p className="oaui-panel-title">{ot('org.addRole')}{parentName ? ` — ${ot('org.parent')}: ${parentName}` : ''}</p>
      <div className="oaui-field-row">
        <label className="oaui-field">{ot('org.name')}<input className="oaui-input" value={name} onChange={(e) => setName(e.target.value)} name="name" maxLength={40} /></label>
        <label className="oaui-field">{ot('org.handle')}<input className="oaui-input" value={handle} placeholder={name.trim()} onChange={(e) => setHandle(e.target.value)} name="handle" maxLength={32} /></label>
      </div>
      {h && <p className={validHandle(h) ? 'oaui-muted oaui-small' : 'oaui-warn'} data-handle-hint>{ot('org.handleHint', { handle: h })}</p>}
      <div className="oaui-field-row">
        <label className="oaui-field">{ot('org.rep')}<MemberSelect members={members} value={rep} onChange={setRep} name="rep" /></label>
        <label className="oaui-field">{ot('org.phase')}
          <select className="oaui-select" value={phase} onChange={(e) => setPhase(e.target.value)} name="phase">
            <option value="">{ot('org.noPhase')}</option>
            {free.map((p) => <option key={p} value={p}>{ot(`phase.${p}` as OtKey)}</option>)}
          </select>
        </label>
      </div>
      <div className="oaui-dialog-foot">
        <button className="oaui-link" onClick={onClose}>{ot('dialog.cancel')}</button>
        <button className="oaui-btn" disabled={busy || !ok} onClick={submit} data-submit>{ot('team.add')}</button>
      </div>
    </div>
  );
}

function UnitEditor({ pid, unit, units, members, canEdit, onDone, onAddUnder }: {
  pid: string; unit: OrgUnit; units: OrgUnit[]; members: Member[]; canEdit: boolean; onDone: (d: OrgData) => void; onAddUnder: () => void;
}) {
  const [name, setName] = useState(unit.name);
  const [handle, setHandle] = useState(unit.handle);
  const [parent, setParent] = useState(unit.parent_id ?? '');
  const [rep, setRep] = useState(unit.representative?.member_id ?? '');
  const [busy, setBusy] = useState(false);
  const fromAssignment = unit.representative_from === 'assignment';
  const parents = units.filter((u) => u.id !== unit.id && canMoveUnder(units, unit.id, u.id));
  const run = async (fn: () => Promise<OrgData>) => {
    setBusy(true);
    try { onDone(await fn()); } catch (e) { toast.error(ot('dialog.failed', { why: errorText(e) })); } finally { setBusy(false); }
  };
  const changes: Record<string, unknown> = {};
  if (name.trim() && name.trim() !== unit.name) changes.name = name.trim();
  if (handle.trim() && handle.trim() !== unit.handle) changes.handle = handle.trim();
  if ((parent || null) !== unit.parent_id) changes.parent_id = parent || null;
  if (!fromAssignment && rep && rep !== unit.representative?.member_id) changes.member_id = rep;
  const ok = Object.keys(changes).length > 0 && validHandle(handle.trim());
  const hasKids = units.some((u) => u.parent_id === unit.id);
  return (
    <div className="oaui-editor" data-org-editor={unit.name}>
      <p className="oaui-panel-title">{unit.name}<span className="oaui-mono oaui-muted oaui-small"> @{unit.handle}</span></p>
      <div className="oaui-field-row">
        <label className="oaui-field">{ot('org.name')}<input className="oaui-input" value={name} onChange={(e) => setName(e.target.value)} name="name" disabled={!canEdit} maxLength={40} /></label>
        <label className="oaui-field">{ot('org.handle')}<input className="oaui-input" value={handle} onChange={(e) => setHandle(e.target.value)} name="handle" disabled={!canEdit} maxLength={32} /></label>
      </div>
      <p className="oaui-muted oaui-small">{ot('org.handleHint', { handle: handle.trim() || unit.handle })}</p>
      <div className="oaui-field-row">
        <label className="oaui-field">{ot('org.rep')}
          <MemberSelect members={members} value={rep} onChange={setRep} name="rep" disabled={!canEdit || fromAssignment} />
        </label>
        <label className="oaui-field">{ot('org.parent')}
          <select className="oaui-select" value={parent} onChange={(e) => setParent(e.target.value)} name="parent" disabled={!canEdit}>
            {canMoveUnder(units, unit.id, null) && <option value="">{ot('org.top')}</option>}
            {parents.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
          </select>
        </label>
      </div>
      {fromAssignment && unit.phase && <p className="oaui-muted oaui-small" data-rep-from-assignment>{ot('org.repFromAssignment', { phase: ot(`phase.${unit.phase}` as OtKey) })} — {ot('org.repFollowsAssignment')}</p>}
      <p className="oaui-muted oaui-small">{ot('org.depthLimit', { n: ORG_MAX_DEPTH })}</p>
      {canEdit && (
        <div className="oaui-dialog-foot">
          {!hasKids && <button className="oaui-link danger" disabled={busy} data-org-delete onClick={() => {
            if (window.confirm(ot('org.deleteConfirm', { name: unit.name }))) void run(() => deleteOrgUnit(pid, unit.id));
          }}>{ot('org.delete')}</button>}
          <button className="oaui-link" disabled={busy} onClick={onAddUnder} data-org-add-under>{ot('org.addUnder')}</button>
          <button className="oaui-btn" disabled={busy || !ok} data-submit onClick={() => run(() => patchOrgUnit(pid, unit.id, changes))}>{ot('org.save')}</button>
        </div>
      )}
    </div>
  );
}
