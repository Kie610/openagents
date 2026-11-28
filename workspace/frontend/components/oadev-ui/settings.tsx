'use client';

/**
 * Settings (spec U7): the whole screen — no rail, no second column, no right
 * panel (plan §6 exception). One frame for every section: "← back to work",
 * the section list on the left, and a table with the selected row's detail.
 * Who may change what comes from the API (can_manage, or 403 for principals);
 * versioned things are saved on the version the edit started from (409 = reload).
 */
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useState, type ReactNode } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { ArrowLeft, Plus } from 'lucide-react';
import { MarkdownContent } from '@/components/chat/markdown-content';
import { ApiError } from '@/lib/api';
import {
  archiveEnv, archiveTemplate, createEnv, createTemplate, effectiveShell, expandTemplate, getEnv, getShellChoice, getSkill, getTemplate,
  issuePrincipal, listEnvs, listPrincipals, listSkills, listSkillSyncs, listTemplates, patchEnv, putShellChoice,
  releaseAllocation, revokePrincipal, rotatePrincipal, skillBody, startExpansion, updateSkill, updateTemplate,
  type Env, type EnvFields, type Principal, type Template,
} from '@/lib/oadev-ui/client';
import { formatStamp } from '@/lib/oadev-ui/format';
import { ot, type OtKey } from '@/lib/oadev-ui/i18n';
import { qk } from '@/lib/oadev-ui/keys';
import { paths, SETTINGS, type SettingsSection } from '@/lib/oadev-ui/routes';
import { parseJsonObject, splitList, splitScopes, templateRoles } from '@/lib/oadev-ui/u7';
import { useShell } from './shell-context';
import { errorText } from './task-actions';

const stamp = (s: string | null | undefined) => (s ? formatStamp(s) : '—');
const who = (s: string | null | undefined) => (s || '').replace(/^human:|^openagents:/, '');

function failed(e: unknown) {
  toast.error(ot('dialog.failed', { why: errorText(e) }));
}

function useSel(section: SettingsSection): [string | null, (id: string | null) => void] {
  const { ws } = useShell();
  const router = useRouter();
  const params = useSearchParams();
  const sel = params.get('sel');
  const from = params.get('from') || undefined;
  return [sel, (id) => router.replace(paths.settings(ws, section, { sel: id || undefined, from }), { scroll: false })];
}

export function SettingsScreen({ section }: { section: SettingsSection }) {
  const { ws } = useShell();
  const params = useSearchParams();
  const from = params.get('from');
  const back = from && from.startsWith(`/w/${encodeURIComponent(ws)}`) && !from.includes('/settings') ? from : paths.home(ws);
  return (
    <div className="oaui-settings" data-settings={section}>
      <header className="oaui-settings-head">
        <Link href={back} className="oaui-link oaui-back" data-settings-back><ArrowLeft size={14} />{ot('settings.back')}</Link>
        <h1>{ot('settings.title')}</h1>
      </header>
      <div className="oaui-settings-body">
        <nav className="oaui-settings-nav" aria-label={ot('settings.title')}>
          {SETTINGS.map((s) => (
            <Link key={s} href={paths.settings(ws, s, { from: from || undefined })} className={`oaui-item${s === section ? ' sel' : ''}`} data-settings-nav={s}>
              {ot(`settings.${s}` as OtKey)}
            </Link>
          ))}
        </nav>
        <main className="oaui-settings-main">
          {section === 'templates' && <Templates />}
          {section === 'envs' && <Envs />}
          {section === 'skills' && <Skills />}
          {section === 'principals' && <Principals />}
          {section === 'display' && <Display />}
        </main>
      </div>
    </div>
  );
}

function Section({ title, note, action, children }: { title: string; note?: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="oaui-settings-section">
      <div className="oaui-settings-title"><h2>{title}</h2>{action}</div>
      {note && <p className="oaui-muted">{note}</p>}
      {children}
    </section>
  );
}

function ReadOnly({ manage }: { manage: boolean | undefined }) {
  return manage === false ? <p className="oaui-notice" data-read-only>{ot('settings.readOnly')}</p> : null;
}

// ------------------------------------------------------------------ templates

function Templates() {
  const { scope } = useShell();
  const qc = useQueryClient();
  const [kind, setKind] = useState('');
  const [sel, setSel] = useSel('templates');
  const [creating, setCreating] = useState(false);
  const list = useQuery({ queryKey: qk.settings(scope, 'templates', kind), queryFn: () => listTemplates(kind || undefined) });
  const manage = list.data?.can_manage;
  return (
    <Section title={ot('settings.templates')} note={ot('settings.templatesNote')}
      action={manage && <button className="oaui-btn small" data-new-template onClick={() => setCreating(true)}><Plus size={14} />{ot('settings.new')}</button>}>
      <ReadOnly manage={manage} />
      <div className="oaui-tabs" role="tablist">
        {['', 'project', 'decomposition'].map((k) => (
          <button key={k || 'all'} role="tab" aria-selected={kind === k} className={kind === k ? 'on' : ''} onClick={() => setKind(k)}>{ot(`tmpl.kind.${k || 'all'}` as OtKey)}</button>
        ))}
      </div>
      {creating && <TemplateEditor onClose={() => { setCreating(false); void qc.invalidateQueries({ queryKey: qk.settings(scope, 'templates') }); }} />}
      {list.isLoading ? <div className="oaui-skeleton" /> : (list.data?.templates ?? []).length === 0 ? <div className="oaui-empty">{ot('settings.empty')}</div> : (
        <table className="oaui-table" data-templates>
          <thead><tr><th>{ot('col.name')}</th><th>{ot('docs.kind')}</th><th className="num">{ot('docs.version')}</th><th>{ot('docs.updatedBy')}</th><th>{ot('docs.updatedAt')}</th></tr></thead>
          <tbody>
            {(list.data?.templates ?? []).map((t) => (
              <tr key={t.id} className={sel === t.id ? 'sel' : ''} data-template={t.id} onClick={() => setSel(t.id)}>
                <td>{t.name}{t.description && <div className="oaui-muted oaui-snippet">{t.description}</div>}</td>
                <td>{ot(`tmpl.kind.${t.kind}` as OtKey)}</td>
                <td className="oaui-mono num">v{t.version}</td>
                <td>{who(t.updated_by)}</td>
                <td className="oaui-mono">{stamp(t.updated_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {sel && <TemplateDetail tid={sel} />}
    </Section>
  );
}

function TemplateDetail({ tid }: { tid: string }) {
  const { ws, scope } = useShell();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: qk.settings(scope, 'template', tid), queryFn: () => getTemplate(tid) });
  const [mode, setMode] = useState<'view' | 'edit' | 'expand'>('view');
  const d = q.data;
  if (!d) return <div className="oaui-skeleton" />;
  const t = d.template;
  const refresh = () => void qc.invalidateQueries({ queryKey: qk.settings(scope) });
  const roles = templateRoles(t.body);
  return (
    <div className="oaui-settings-detail" data-template-detail={tid}>
      <h3>{t.name} <span className="oaui-mono oaui-muted">v{t.version}</span></h3>
      {t.description && <p>{t.description}</p>}
      <div className="oaui-panel-actions">
        {d.can_manage && mode === 'view' && <button className="oaui-link" data-edit-template onClick={() => setMode('edit')}>{ot('docs.edit')}</button>}
        {t.kind === 'project' && mode === 'view' && <button className="oaui-btn small" data-expand-template onClick={() => setMode('expand')}>{ot('tmpl.expand')}</button>}
        {d.can_manage && mode === 'view' && (
          <button className="oaui-link danger" onClick={async () => {
            if (!window.confirm(ot('tmpl.archiveConfirm'))) return;
            try { await archiveTemplate(tid); refresh(); } catch (e) { failed(e); }
          }}>{ot('docs.archive')}</button>
        )}
      </div>
      {mode === 'edit' && <TemplateEditor template={t} onClose={() => { setMode('view'); refresh(); }} />}
      {mode === 'expand' && <ExpandForm tid={tid} roles={roles} onClose={() => { setMode('view'); refresh(); }} />}
      {mode === 'view' && (
        <>
          {roles.length > 0 && <p className="oaui-muted" data-roles>{ot('tmpl.roles')}: {roles.map((r) => `${r.key}（${r.kind}）`).join('、')}</p>}
          <pre className="oaui-json" data-template-body>{JSON.stringify(t.body, null, 2)}</pre>
          <h4 className="oaui-cat">{ot('tmpl.expansions')}</h4>
          {d.expansions.length === 0 ? <p className="oaui-muted">{ot('tmpl.noExpansions')}</p> : (
            <table className="oaui-table" data-expansions>
              <tbody>
                {d.expansions.map((x) => (
                  <tr key={x.id}>
                    <td><Link href={paths.project(ws, x.project_id)}>{x.project_id.slice(0, 8)}</Link></td>
                    <td className="oaui-mono">v{x.template_version}</td>
                    <td>{x.started ? ot('tmpl.started') : (
                      <button className="oaui-link" onClick={async () => { try { await startExpansion(x.id); refresh(); } catch (e) { failed(e); } }}>{ot('tmpl.start')}</button>
                    )}</td>
                    <td>{who(x.expanded_by)}</td><td className="oaui-mono">{stamp(x.expanded_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </div>
  );
}

function TemplateEditor({ template, onClose }: { template?: Template; onClose: () => void }) {
  const [kind, setKind] = useState<string>(template?.kind ?? 'decomposition');
  const [name, setName] = useState(template?.name ?? '');
  const [description, setDescription] = useState(template?.description ?? '');
  const [text, setText] = useState(template ? JSON.stringify(template.body, null, 2) : '{\n  "items": []\n}');
  const [base] = useState(template?.version ?? 0);     // the version this edit started from (U6 rule)
  const [busy, setBusy] = useState(false);
  const parsed = parseJsonObject(text);
  const save = async () => {
    if (!name.trim() || !parsed.ok || busy) return;
    setBusy(true);
    try {
      if (template) await updateTemplate(template.id, { expected_version: base, name: name.trim(), description: description.trim() || undefined, body: parsed.value });
      else await createTemplate({ kind, name: name.trim(), description: description.trim() || undefined, body: parsed.value });
      toast.success(ot('docs.saved'));
      onClose();
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) { toast.error(ot('docs.conflict')); onClose(); } else failed(e);
    } finally { setBusy(false); }
  };
  return (
    <div className="oaui-editor" data-template-editor>
      <div className="oaui-field-row">
        <label className="oaui-field">{ot('tmpl.nameLabel')}<input className="oaui-input" value={name} onChange={(e) => setName(e.target.value)} name="name" autoComplete="off" data-1p-ignore data-lpignore="true" /></label>
        {!template && (
          <label className="oaui-field">{ot('docs.kind')}
            <select className="oaui-select" value={kind} onChange={(e) => setKind(e.target.value)} name="kind">
              <option value="decomposition">{ot('tmpl.kind.decomposition')}</option><option value="project">{ot('tmpl.kind.project')}</option>
            </select>
          </label>
        )}
      </div>
      <label className="oaui-field">{ot('wf.description')}<input className="oaui-input" value={description} onChange={(e) => setDescription(e.target.value)} name="description" /></label>
      <label className="oaui-field">{ot('tmpl.body')}<textarea className="oaui-input oaui-textarea" rows={14} value={text} onChange={(e) => setText(e.target.value)} name="body" /></label>
      {!parsed.ok && <p className="oaui-notice" data-json-error>{ot('tmpl.badJson', { why: parsed.error })}</p>}
      <div className="oaui-dialog-foot">
        <button className="oaui-link" onClick={onClose}>{ot('dialog.cancel')}</button>
        <button className="oaui-btn" disabled={busy || !name.trim() || !parsed.ok} onClick={save} data-submit>{ot(template ? 'docs.saveVersion' : 'docs.create')}</button>
      </div>
    </div>
  );
}

function ExpandForm({ tid, roles, onClose }: { tid: string; roles: { key: string; kind: string; default?: string }[]; onClose: () => void }) {
  const { ws } = useShell();
  const router = useRouter();
  const [name, setName] = useState('');
  const [bind, setBind] = useState<Record<string, string>>(Object.fromEntries(roles.map((r) => [r.key, r.default ?? ''])));
  const [start, setStart] = useState(true);
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (!name.trim() || busy) return;
    setBusy(true);
    try {
      const r = await expandTemplate(tid, { name: name.trim(), bindings: Object.fromEntries(Object.entries(bind).filter(([, v]) => v.trim()).map(([k, v]) => [k, v.trim()])), start });
      toast.success(ot('tmpl.expanded'));
      onClose();
      router.push(paths.project(ws, r.project_id));
    } catch (e) { failed(e); } finally { setBusy(false); }
  };
  return (
    <div className="oaui-editor" data-expand-form>
      <label className="oaui-field">{ot('tmpl.projectName')}<input className="oaui-input" value={name} onChange={(e) => setName(e.target.value)} name="name" autoComplete="off" data-1p-ignore data-lpignore="true" /></label>
      {roles.map((r) => (
        <label key={r.key} className="oaui-field">{ot('tmpl.bindRole', { role: r.key, kind: r.kind === 'agent' ? ot('team.agentName') : ot('team.email') })}
          <input className="oaui-input" value={bind[r.key] ?? ''} onChange={(e) => setBind({ ...bind, [r.key]: e.target.value })} name={`role-${r.key}`} />
        </label>
      ))}
      <label className="oaui-check"><input type="checkbox" checked={start} onChange={(e) => setStart(e.target.checked)} name="start" />{ot('tmpl.startNow')}</label>
      <div className="oaui-dialog-foot">
        <button className="oaui-link" onClick={onClose}>{ot('dialog.cancel')}</button>
        <button className="oaui-btn" disabled={busy || !name.trim()} onClick={submit} data-submit>{ot('tmpl.expand')}</button>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ environments

function Envs() {
  const { scope } = useShell();
  const qc = useQueryClient();
  const [sel, setSel] = useSel('envs');
  const [creating, setCreating] = useState(false);
  const list = useQuery({ queryKey: qk.settings(scope, 'envs'), queryFn: listEnvs });
  const manage = list.data?.can_manage;
  const refresh = () => void qc.invalidateQueries({ queryKey: qk.settings(scope) });
  return (
    <Section title={ot('settings.envs')} note={ot('settings.envsNote')}
      action={manage && <button className="oaui-btn small" data-new-env onClick={() => setCreating(true)}><Plus size={14} />{ot('settings.new')}</button>}>
      <ReadOnly manage={manage} />
      {creating && <EnvEditor kinds={list.data?.kinds ?? []} onClose={() => { setCreating(false); refresh(); }} />}
      {list.isLoading ? <div className="oaui-skeleton" /> : (list.data?.envs ?? []).length === 0 ? <div className="oaui-empty">{ot('settings.empty')}</div> : (
        <table className="oaui-table" data-envs>
          <thead><tr><th>{ot('col.name')}</th><th>{ot('docs.kind')}</th><th>{ot('env.location')}</th><th className="num">{ot('env.usage')}</th><th>{ot('team.note')}</th></tr></thead>
          <tbody>
            {(list.data?.envs ?? []).map((e) => {
              const full = e.in_use >= e.capacity;
              return (
                <tr key={e.id} className={sel === e.id ? 'sel' : ''} data-env={e.id} onClick={() => setSel(e.id)}>
                  <td>{e.name}</td><td>{e.kind}</td><td className="oaui-mono oaui-ellipsis">{e.location ?? '—'}</td>
                  <td className={`oaui-mono num${full ? ' warn' : ''}`} data-env-usage>{e.in_use} / {e.capacity}{full ? ` ${ot('env.full')}` : ''}</td>
                  <td className="oaui-muted oaui-ellipsis">{e.note ?? ''}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {sel && <EnvDetail eid={sel} kinds={list.data?.kinds ?? []} />}
    </Section>
  );
}

function EnvDetail({ eid, kinds }: { eid: string; kinds: string[] }) {
  const { scope } = useShell();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: qk.settings(scope, 'env', eid), queryFn: () => getEnv(eid) });
  const [editing, setEditing] = useState(false);
  const d = q.data;
  if (!d) return <div className="oaui-skeleton" />;
  const e = d.env;
  const refresh = () => void qc.invalidateQueries({ queryKey: qk.settings(scope) });
  return (
    <div className="oaui-settings-detail" data-env-detail={eid}>
      <h3>{e.name} <span className="oaui-muted">{e.kind}</span></h3>
      <p className="oaui-muted oaui-mono">{e.location ?? ''} {e.ref ? `・ ${e.ref}` : ''}</p>
      <div className="oaui-panel-actions">
        {d.can_manage && !editing && <button className="oaui-link" data-edit-env onClick={() => setEditing(true)}>{ot('docs.edit')}</button>}
        {d.can_manage && !editing && (
          <button className="oaui-link danger" onClick={async () => {
            if (!window.confirm(ot('env.archiveConfirm'))) return;
            try { await archiveEnv(eid); refresh(); } catch (err) { failed(err); }
          }}>{ot('docs.archive')}</button>
        )}
      </div>
      {editing && <EnvEditor env={e} kinds={kinds} onClose={() => { setEditing(false); refresh(); }} />}
      <h4 className="oaui-cat">{ot('env.active')}</h4>
      {e.allocations.length === 0 ? <p className="oaui-muted">{ot('env.noActive')}</p> : (
        <table className="oaui-table" data-allocations>
          <tbody>
            {e.allocations.map((a) => (
              <tr key={a.id} data-allocation={a.id}>
                <td>{a.holder ?? '—'}</td><td className="oaui-mono">{a.project_id.slice(0, 8)}</td>
                <td className="oaui-mono">{a.expires_at ? `${ot('env.until')} ${stamp(a.expires_at)}` : ''}</td>
                <td><button className="oaui-link danger" data-release={a.id} onClick={async () => {
                  const reason = window.prompt(ot('env.releaseWhy'));
                  if (reason === null) return;
                  try { await releaseAllocation(a.id, reason.trim() || undefined); refresh(); } catch (err) { failed(err); }
                }}>{ot('env.release')}</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <h4 className="oaui-cat">{ot('env.history')}</h4>
      <ul className="oaui-attempts">
        {(e.history ?? []).map((a) => (
          <li key={a.id} className="oaui-muted">{a.holder ?? '—'} ・ {stamp(a.allocated_at)} → {stamp(a.released_at)}{a.release_reason ? ` ・ ${a.release_reason}` : ''}</li>
        ))}
      </ul>
    </div>
  );
}

function EnvEditor({ env, kinds, onClose }: { env?: Env; kinds: string[]; onClose: () => void }) {
  const [f, setF] = useState<EnvFields>({ name: env?.name ?? '', kind: env?.kind ?? kinds[0] ?? '', location: env?.location ?? '', ref: env?.ref ?? '', capacity: env?.capacity ?? 1, note: env?.note ?? '' });
  const [busy, setBusy] = useState(false);
  const save = async () => {
    if (!f.name?.trim() || busy) return;
    setBusy(true);
    try {
      const body = { ...f, name: f.name.trim(), location: f.location?.trim() || undefined, ref: f.ref?.trim() || undefined, note: f.note?.trim() || undefined };
      if (env) await patchEnv(env.id, body); else await createEnv(body);
      toast.success(ot('dates.saved'));
      onClose();
    } catch (e) { failed(e); } finally { setBusy(false); }
  };
  const field = (k: keyof EnvFields, label: OtKey) => (
    <label className="oaui-field">{ot(label)}
      <input className="oaui-input" value={String(f[k] ?? '')} name={k} autoComplete="off" data-1p-ignore data-lpignore="true"
        onChange={(e) => setF({ ...f, [k]: k === 'capacity' ? parseInt(e.target.value.replace(/\D/g, ''), 10) || 1 : e.target.value })} />
    </label>
  );
  return (
    <div className="oaui-editor" data-env-editor>
      <div className="oaui-field-row">
        {field('name', 'env.nameLabel')}
        <label className="oaui-field">{ot('docs.kind')}
          <select className="oaui-select" value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })} name="kind">
            {kinds.map((k) => <option key={k} value={k}>{k}</option>)}
          </select>
        </label>
        {field('capacity', 'env.capacity')}
      </div>
      <div className="oaui-field-row">{field('location', 'env.location')}{field('ref', 'env.ref')}</div>
      {field('note', 'team.note')}
      <p className="oaui-muted">{ot('env.noSecrets')}</p>
      <div className="oaui-dialog-foot">
        <button className="oaui-link" onClick={onClose}>{ot('dialog.cancel')}</button>
        <button className="oaui-btn" disabled={busy || !f.name?.trim()} onClick={save} data-submit>{ot(env ? 'docs.save' : 'docs.create')}</button>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ skills

function Skills() {
  const { scope } = useShell();
  const [sel, setSel] = useSel('skills');
  const [draft, setDraft] = useState('');
  const [q, setQ] = useState('');
  const [onMap, setOnMap] = useState('true');
  const list = useQuery({ queryKey: qk.settings(scope, 'skills', q, onMap), queryFn: () => listSkills({ q, on_map: onMap }) });
  const syncs = useQuery({ queryKey: qk.settings(scope, 'skill-syncs'), queryFn: listSkillSyncs });
  const last = syncs.data?.syncs[0];
  return (
    <Section title={ot('settings.skills')} note={ot('settings.skillsNote')}>
      <ReadOnly manage={list.data?.can_manage} />
      <form className="oaui-toolbar" onSubmit={(e) => { e.preventDefault(); setQ(draft.trim()); }}>
        <input className="oaui-input oaui-search-input" value={draft} onChange={(e) => setDraft(e.target.value)} placeholder={ot('skills.search')} name="q" data-skill-search />
        <select className="oaui-select" value={onMap} onChange={(e) => setOnMap(e.target.value)} aria-label={ot('skills.onMap')}>
          <option value="true">{ot('skills.onMapOnly')}</option><option value="all">{ot('skills.all')}</option>
        </select>
        <span className="oaui-muted" data-last-sync>{last ? ot('skills.lastSync', { at: stamp(last.created_at), commit: (last.source_commit || '').slice(0, 7) }) : ot('skills.noSync')}</span>
      </form>
      {list.isLoading ? <div className="oaui-skeleton" /> : (list.data?.skills ?? []).length === 0 ? <div className="oaui-empty">{ot('settings.empty')}</div> : (
        <table className="oaui-table" data-skills>
          <thead><tr><th>{ot('col.name')}</th><th>{ot('team.phase')}</th><th>{ot('team.role')}</th><th>{ot('docs.tags')}</th><th className="num">{ot('docs.version')}</th></tr></thead>
          <tbody>
            {(list.data?.skills ?? []).map((s) => (
              <tr key={s.id} className={sel === s.id ? 'sel' : ''} data-skill={s.id} onClick={() => setSel(s.id)}>
                <td>{s.title || s.name}{s.description && <div className="oaui-muted oaui-snippet">{s.description}</div>}</td>
                <td>{s.phases.map((p) => ot(`phase.${p}` as OtKey)).join('、')}</td>
                <td>{s.roles.join('、')}</td>
                <td>{s.tags.join('、')}</td>
                <td className="oaui-mono num">v{s.current_version}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {sel && <SkillDetail sid={sel} />}
    </Section>
  );
}

function SkillDetail({ sid }: { sid: string }) {
  const { scope } = useShell();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: qk.settings(scope, 'skill', sid), queryFn: () => getSkill(sid) });
  const body = useQuery({ queryKey: qk.settings(scope, 'skill-body', sid), queryFn: () => skillBody(sid) });
  const [editing, setEditing] = useState(false);
  const d = q.data;
  if (!d) return <div className="oaui-skeleton" />;
  const s = d.skill;
  return (
    <div className="oaui-settings-detail" data-skill-detail={sid}>
      <h3>{s.title || s.name} <span className="oaui-mono oaui-muted">{s.source_path}</span></h3>
      {s.when.length > 0 && <p className="oaui-muted">{ot('skills.when')}: {s.when.join(' / ')}</p>}
      {d.can_manage && !editing && <button className="oaui-link" data-edit-skill onClick={() => setEditing(true)}>{ot('skills.editOverlay')}</button>}
      {editing && <SkillOverlay sid={sid} version={s.version} phases={s.phases} roles={s.roles} tags={s.tags}
        onClose={() => { setEditing(false); void qc.invalidateQueries({ queryKey: qk.settings(scope) }); }} />}
      <p className="oaui-muted">{ot('skills.versions')}: {d.versions.map((v) => `v${v.version}${v.source_commit ? `（${v.source_commit.slice(0, 7)}）` : ''}`).join('、')}</p>
      <article className="oaui-doc-body" data-skill-body>{body.data ? <MarkdownContent content={body.data.body} agentNames={[]} /> : <div className="oaui-skeleton" />}</article>
    </div>
  );
}

function SkillOverlay({ sid, version, phases, roles, tags, onClose }: { sid: string; version: number; phases: string[]; roles: string[]; tags: string[]; onClose: () => void }) {
  const [p, setP] = useState(phases.join(', '));
  const [r, setR] = useState(roles.join(', '));
  const [t, setT] = useState(tags.join(', '));
  const [base] = useState(version);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try { await updateSkill(sid, { expected_version: base, phases: splitList(p), roles: splitList(r), tags: splitList(t) }); toast.success(ot('dates.saved')); onClose(); }
    catch (e) { if (e instanceof ApiError && e.status === 409) { toast.error(ot('docs.conflict')); onClose(); } else failed(e); }
    finally { setBusy(false); }
  };
  return (
    <div className="oaui-editor" data-skill-editor>
      <label className="oaui-field">{ot('skills.phases')}<input className="oaui-input" value={p} onChange={(e) => setP(e.target.value)} name="phases" /></label>
      <label className="oaui-field">{ot('skills.roles')}<input className="oaui-input" value={r} onChange={(e) => setR(e.target.value)} name="roles" /></label>
      <label className="oaui-field">{ot('docs.tags')}<input className="oaui-input" value={t} onChange={(e) => setT(e.target.value)} name="tags" /></label>
      <div className="oaui-dialog-foot">
        <button className="oaui-link" onClick={onClose}>{ot('dialog.cancel')}</button>
        <button className="oaui-btn" disabled={busy} onClick={save} data-submit>{ot('docs.save')}</button>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ machine principals

function Principals() {
  const { scope } = useShell();
  const qc = useQueryClient();
  const [sel, setSel] = useSel('principals');
  const [issuing, setIssuing] = useState(false);
  // the plain token lives only here, only until the notice is closed (never in the query cache)
  const [shown, setShown] = useState<{ name: string; token: string } | null>(null);
  const list = useQuery({ queryKey: qk.settings(scope, 'principals'), queryFn: listPrincipals, retry: false });
  const refresh = () => void qc.invalidateQueries({ queryKey: qk.settings(scope, 'principals') });
  if (list.isError) {
    const forbidden = list.error instanceof ApiError && list.error.status === 403;
    return <Section title={ot('settings.principals')}><p className="oaui-notice" data-principals-forbidden>{forbidden ? ot('principals.adminOnly') : errorText(list.error)}</p></Section>;
  }
  const presets = list.data?.presets ?? {};
  const act = async (fn: () => Promise<{ principal: Principal; token: string } | unknown>, name: string) => {
    try {
      const r = await fn();
      if (r && typeof r === 'object' && 'token' in r) setShown({ name, token: (r as { token: string }).token });
      refresh();
    } catch (e) { failed(e); }
  };
  return (
    <Section title={ot('settings.principals')} note={ot('settings.principalsNote')}
      action={<button className="oaui-btn small" data-issue-principal onClick={() => setIssuing(true)}><Plus size={14} />{ot('principals.issue')}</button>}>
      {shown && (
        <div className="oaui-token" data-token-once role="alert">
          <p>{ot('principals.tokenOnce', { name: shown.name })}</p>
          <code data-token>{shown.token}</code>
          <div className="oaui-panel-actions">
            <button className="oaui-btn small" onClick={() => { void navigator.clipboard?.writeText(shown.token); toast.success(ot('principals.copied')); }}>{ot('principals.copy')}</button>
            <button className="oaui-link" data-token-close onClick={() => setShown(null)}>{ot('principals.closeToken')}</button>
          </div>
        </div>
      )}
      {issuing && <IssueForm presets={presets} onClose={() => setIssuing(false)}
        onIssued={(name, token) => { setIssuing(false); setShown({ name, token }); refresh(); }} />}
      {list.isLoading ? <div className="oaui-skeleton" /> : (list.data?.principals ?? []).length === 0 ? <div className="oaui-empty">{ot('settings.empty')}</div> : (
        <table className="oaui-table" data-principals>
          <thead><tr><th>{ot('col.name')}</th><th>{ot('principals.prefix')}</th><th>{ot('principals.scopes')}</th><th>{ot('principals.agents')}</th><th>{ot('wbs.status')}</th><th>{ot('principals.lastUsed')}</th><th /></tr></thead>
          <tbody>
            {(list.data?.principals ?? []).map((p) => (
              <tr key={p.id} className={sel === p.id ? 'sel' : ''} data-principal={p.name} onClick={() => setSel(p.id)}>
                <td>{p.name}</td><td className="oaui-mono">{p.token_prefix}…</td>
                <td className="oaui-mono oaui-ellipsis">{p.scopes.join(' ')}</td><td>{p.agents.join('、')}</td>
                <td data-principal-status={p.status}>{ot(`principals.status.${p.status}` as OtKey)}</td>
                <td className="oaui-mono">{stamp(p.last_used_at)}</td>
                <td onClick={(e) => e.stopPropagation()}>{p.status === 'active' && (
                  <span className="oaui-inline">
                    <button className="oaui-link" data-rotate={p.name} onClick={() => { if (window.confirm(ot('principals.rotateConfirm', { name: p.name }))) void act(() => rotatePrincipal(p.id), p.name); }}>{ot('principals.rotate')}</button>
                    <button className="oaui-link danger" data-revoke={p.name} onClick={() => { if (window.confirm(ot('principals.revokeConfirm', { name: p.name }))) void act(() => revokePrincipal(p.id), p.name); }}>{ot('principals.revoke')}</button>
                  </span>
                )}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Section>
  );
}

function IssueForm({ presets, onClose, onIssued }: { presets: Record<string, { agents: string[]; scopes: string[] }>; onClose: () => void; onIssued: (name: string, token: string) => void }) {
  const names = Object.keys(presets);
  const [name, setName] = useState(names[0] ?? '');
  const [custom, setCustom] = useState(false);
  const [scopes, setScopes] = useState('');
  const [agents, setAgents] = useState('');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (!name.trim() || busy) return;
    setBusy(true);
    try {
      const r = await issuePrincipal(custom ? { name: name.trim(), scopes: splitScopes(scopes), agents: splitList(agents), note: note.trim() || undefined }
        : { name: name.trim(), note: note.trim() || undefined });
      onIssued(r.principal.name, r.token);
    } catch (e) { failed(e); } finally { setBusy(false); }
  };
  return (
    <div className="oaui-editor" data-issue-form>
      <label className="oaui-check"><input type="checkbox" checked={custom} onChange={(e) => { setCustom(e.target.checked); setName(e.target.checked ? '' : names[0] ?? ''); }} name="custom" />{ot('principals.custom')}</label>
      {custom ? (
        <>
          <label className="oaui-field">{ot('principals.nameLabel')}<input className="oaui-input" value={name} onChange={(e) => setName(e.target.value)} name="name" autoComplete="off" data-1p-ignore data-lpignore="true" /></label>
          <label className="oaui-field">{ot('principals.scopesHint')}<input className="oaui-input" value={scopes} onChange={(e) => setScopes(e.target.value)} name="scopes" /></label>
          <label className="oaui-field">{ot('principals.agents')}<input className="oaui-input" value={agents} onChange={(e) => setAgents(e.target.value)} name="agents" /></label>
        </>
      ) : (
        <label className="oaui-field">{ot('principals.preset')}
          <select className="oaui-select" value={name} onChange={(e) => setName(e.target.value)} name="preset">
            {names.map((n) => <option key={n} value={n}>{n}（{presets[n].scopes.join(' ')}）</option>)}
          </select>
        </label>
      )}
      <label className="oaui-field">{ot('team.note')}<input className="oaui-input" value={note} onChange={(e) => setNote(e.target.value)} name="note" /></label>
      <div className="oaui-dialog-foot">
        <button className="oaui-link" onClick={onClose}>{ot('dialog.cancel')}</button>
        <button className="oaui-btn" disabled={busy || !name.trim()} onClick={submit} data-submit>{ot('principals.issue')}</button>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ display (personal)

function Display() {
  const { ws, scope } = useShell();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: qk.settings(scope, 'shell'), queryFn: getShellChoice });
  const [busy, setBusy] = useState(false);
  // the click shows at once; a failed save puts the stored choice back
  const [picked, setPicked] = useState<'new' | 'legacy' | null>(null);
  const choice = picked ?? effectiveShell(q.data);
  const set = async (c: 'new' | 'legacy') => {
    setPicked(c);
    setBusy(true);
    try { await putShellChoice(c); void qc.invalidateQueries({ queryKey: qk.settings(scope, 'shell') }); toast.success(ot('dates.saved')); }
    catch (e) { setPicked(null); failed(e); } finally { setBusy(false); }
  };
  return (
    <Section title={ot('settings.display')} note={ot('settings.displayNote')}>
      <div className="oaui-choice" role="radiogroup" data-shell-choice={q.data ?? 'unset'}>
        {(['new', 'legacy'] as const).map((c) => (
          <label key={c} className="oaui-check">
            <input type="radio" name="shell" checked={choice === c} disabled={busy || q.isLoading} onChange={() => set(c)} data-shell={c} />
            {ot(`display.${c}` as OtKey)}
          </label>
        ))}
      </div>
      <p className="oaui-muted">{ot('display.legacySettings')} <a className="oaui-link" href={`/${encodeURIComponent(ws)}/settings?legacy=1`} data-legacy-settings>{ot('display.openLegacy')}</a></p>
    </Section>
  );
}
