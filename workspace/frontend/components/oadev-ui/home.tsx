'use client';

/**
 * Home (Kie, 2026-11-27: home v2). The centre is cross-project progress, in tabs:
 *   俯瞰  — the cross-project overview table (U5), rows = projects, columns = measures
 *   指標  — one project's metrics (U5 parts), with a project picker
 *   日次  — "since you last looked" (U2), then today and yesterday side by side
 *          (the same home-summary read, asked for two windows), then the oldest waits
 * The rail and the second column (横断俯瞰／受信箱／知見) do not change here.
 */
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useEffect, useRef } from 'react';
import { useQuery } from '@tanstack/react-query';
import { getAgentPresence, getHomeSummary, getUiSetting, patchUiSetting, type HomeSummary } from '@/lib/oadev-ui/client';
import { formatStamp } from '@/lib/oadev-ui/format';
import { dayWindows, HOME_TABS, type HomeTab } from '@/lib/oadev-ui/home';
import { ot, type OtKey } from '@/lib/oadev-ui/i18n';
import { compactTokens, formatUsd } from '@/lib/oadev-ui/u9';
import { qk } from '@/lib/oadev-ui/keys';
import { paths } from '@/lib/oadev-ui/routes';
import { age } from '@/lib/oadev-ui/tasks';
import { useShell } from './shell-context';
import { useHomeSummary, useInbox } from './queries';
import { placeOf } from './inbox';
import { CrossTable, useCross } from './cross';
import { MetricsView, RANGES } from './metrics';
import { Orb, Vital } from './instruments';
import { delta, vitals } from '@/lib/oadev-ui/u10';

export function HomeScreen() {
  const { ws } = useShell();
  const router = useRouter();
  const params = useSearchParams();
  const tab: HomeTab = (HOME_TABS as readonly string[]).includes(params.get('tab') || '') ? (params.get('tab') as HomeTab) : 'overview';
  return (
    <div className="oaui-screen" data-home={tab}>
      <div className="oaui-center-head">
        <span>{ot('screen.home')}</span>
        <div className="oaui-subtabs" role="tablist">
          {HOME_TABS.map((t) => (
            <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? 'on' : ''} data-home-tab={t}
              onClick={() => router.replace(paths.home(ws, { tab: t }), { scroll: false })}>{ot(`home.tab.${t}` as OtKey)}</button>
          ))}
        </div>
      </div>
      {tab === 'overview' && <HomeOverview />}
      {tab === 'metrics' && <HomeMetrics />}
      {tab === 'daily' && <Daily />}
    </div>
  );
}

/**
 * U10 H1 「計器盤」: the vital band (judgement waits → stalls → WIP → done today → tokens / 7 days), then the
 * cross-project table and the judgement queue side by side. Every figure comes from the same reads as before
 * (inbox counts, the overview rows, the home summary for today and yesterday); a delta is shown only where
 * yesterday is known (done today), never guessed.
 */
function HomeOverview() {
  const { ws } = useShell();
  const router = useRouter();
  const inbox = useInbox();
  const cross = useCross();
  const w = dayWindows(new Date());
  const today = useWindow(w.today.since, undefined);
  const yesterday = useWindow(w.yesterday.since, w.yesterday.until);
  const v = vitals(inbox.data?.counts, cross.rows);
  const doneDelta = today.data && yesterday.data ? delta(today.data.completed.count, yesterday.data.completed.count) : null;
  // N1/N2: the judgement queue is the red rows (what needs this person), each with its project
  const queue = (inbox.data?.items ?? []).filter((i) => (i.level ? i.level === 'action' : i.kind !== 'stall')).slice(0, 6);
  return (
    <div className="oaui-h1" data-h1>
      <AgentOrbs />
      <div className="oaui-vitals" data-vitals>
        <Vital id="decisions" label={ot('h1.decisions')} value={v?.decisions} unit={ot('h1.unitItems')} tone={v && v.decisions > 0 ? 'bad' : undefined}
          href={`${paths.inbox(ws)}?section=action`}
          note={<span className="oaui-muted">{ot('h1.decisionsNote')}</span>} />
        <Vital id="stalled" label={ot('h1.stalled')} value={v?.stalled} unit={ot('h1.unitItems')} tone={v && v.stalled > 0 ? 'warn' : undefined}
          href={`${paths.inbox(ws)}?section=stopped`}
          note={<span className="oaui-muted">{ot('h1.stalledNote')}</span>} />
        <Vital id="wip" label={ot('h1.wip')} value={v?.wip} unit={ot('h1.unitItems')} note={<span className="oaui-muted">{ot('h1.wipNote')}</span>} />
        <Vital id="done" label={ot('h1.done')} value={today.data?.completed.count} unit={ot('h1.unitItems')}
          note={doneDelta ? <span className={`oaui-delta ${doneDelta.dir}`}>{doneDelta.text} {ot('h1.vsYesterday')}</span> : <span className="oaui-muted">—</span>} />
        <Vital id="tokens" label={ot('h1.tokens')} value={v?.tokens7d} note={<span className="oaui-muted">{ot('h1.tokensNote')}</span>} />
      </div>
      <div className="oaui-h1-cols">
        <section className="oaui-h1-panel" data-h1-cross>
          <h3 className="oaui-chart-head"><span>{ot('screen.cross')}</span></h3>
          <CrossTable />
        </section>
        <section className="oaui-h1-panel" data-h1-queue>
          <h3 className="oaui-chart-head"><span>{ot('h1.queue')}</span><span className="oaui-muted oaui-mono">{v ? v.decisions : ''}</span></h3>
          {inbox.isLoading ? <div className="oaui-skeleton" /> : queue.length === 0 ? <p className="oaui-muted">{ot('inbox.empty')}</p> : (
            <ul className="oaui-queue">
              {queue.map((it) => (
                <li key={it.id} data-queue-item={it.id}>
                  <button className="oaui-link oaui-queue-row" onClick={() => router.push(`${paths.inbox(ws)}?sel=${encodeURIComponent(it.id)}`)}>
                    <span className={`oaui-tag kind-${it.kind}`}>{ot(`inbox.kind.${it.kind}` as OtKey)}</span>
                    <span className="oaui-ellipsis">{it.summary.what}</span>
                    {it.summary.where && <span className="oaui-muted oaui-ellipsis oaui-small" data-queue-project>{it.summary.where}</span>}
                    <span className="oaui-mono oaui-muted">{age(it.waiting_since)}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          <Link className="oaui-link" href={paths.inbox(ws)}>{ot('h1.openInbox')}</Link>
        </section>
      </div>
    </div>
  );
}

/** The agents of the workspace as state orbs (parts shelf): busy = moving, idle = still, offline = grey. */
function AgentOrbs() {
  const { scope } = useShell();
  const q = useQuery({ queryKey: [...qk.all(scope), 'agent-presence'], queryFn: getAgentPresence, staleTime: 30_000, refetchInterval: 60_000 });
  const agents = q.data?.agents ?? [];
  if (!agents.length) return null;
  return (
    <div className="oaui-orbs" data-orbs>
      {agents.map((a) => (
        <span key={a.name} className="oaui-orb-chip" data-agent={a.name}>
          <Orb state={a.state} label={`${a.display_name}: ${ot(`h1.orb.${a.state}` as OtKey)}`} />{a.display_name}
        </span>
      ))}
    </div>
  );
}

function HomeMetrics() {
  const { ws } = useShell();
  const router = useRouter();
  const params = useSearchParams();
  const cross = useCross();
  const rows = cross.rows ?? [];
  const pid = params.get('project') || rows[0]?.project_id;
  const range = params.get('range') || '30d';
  const go = (patch: Record<string, string>) =>
    router.replace(paths.home(ws, { tab: 'metrics', project: pid, range, ...patch }), { scroll: false });
  return (
    <>
      <div className="oaui-toolbar">
        <select className="oaui-select" value={pid ?? ''} onChange={(e) => go({ project: e.target.value })} aria-label={ot('cross.project')} data-home-project>
          {rows.map((r) => <option key={r.project_id} value={r.project_id}>{r.name}</option>)}
        </select>
        <span className="oaui-range" role="group" aria-label={ot('metrics.range')}>
          {RANGES.map((r) => (
            <button key={r} className={r === range ? 'on' : ''} aria-pressed={r === range} data-range={r} onClick={() => go({ range: r })}>{r}</button>
          ))}
        </span>
        {pid && <Link className="oaui-link" href={paths.tasks(ws, pid, { view: 'metrics', range })}>{ot('home.openProjectMetrics')}</Link>}
      </div>
      {cross.isLoading ? <div className="oaui-skeleton" /> : pid ? <MetricsView key={pid} pid={pid} /> : <div className="oaui-empty">{ot('cross.empty')}</div>}
    </>
  );
}

function useWindow(since: string, until: string | undefined) {
  const { scope } = useShell();
  return useQuery({
    queryKey: [...qk.home(scope, since), until ?? 'now', 'daily'],
    queryFn: () => getHomeSummary(since, until, 20),
    staleTime: 30_000,
  });
}

function DayColumn({ label, s, day }: { label: string; s?: HomeSummary; day: 'today' | 'yesterday' }) {
  const { ws } = useShell();
  if (!s) return <section className="oaui-day"><h3 className="oaui-cat">{label}</h3><div className="oaui-skeleton" /></section>;
  return (
    <section className="oaui-day" data-day={day}>
      <h3 className="oaui-cat">{label}</h3>
      <h4>{ot('home.completed')} <span className="oaui-mono" data-day-count={`${day}-completed`}>{s.completed.count}</span></h4>
      <ul>{s.completed.items.length === 0 ? <li className="oaui-muted">{ot('home.nothing')}</li> : s.completed.items.map((i) => (
        <li key={i.id} className="oaui-ellipsis"><Link href={paths.task(ws, i.project_id, i.id)}>{i.title}</Link> <span className="oaui-muted">{i.project}</span></li>
      ))}</ul>
      <h4>{ot('home.decisions')} <span className="oaui-mono" data-day-count={`${day}-decisions`}>{s.decisions.count}</span></h4>
      <ul>{s.decisions.items.length === 0 ? <li className="oaui-muted">{ot('home.nothing')}</li> : s.decisions.items.map((d, n) => (
        <li key={`${d.kind}-${n}`} className="oaui-ellipsis">{d.what}（{d.result}）</li>
      ))}</ul>
      <h4>{ot('home.issues')} <span className="oaui-mono">{s.issues.count}</span></h4>
      <h4>{ot('home.cost')}</h4>
      <p className="oaui-mono" data-day-cost={day} title={`${s.cost.input_tokens} / ${s.cost.output_tokens}`}>{ot('cost.tokens', { input: compactTokens(s.cost.input_tokens), output: compactTokens(s.cost.output_tokens) })}</p>
      <p className="oaui-muted">{ot('cost.reported', { usd: formatUsd(s.cost.reported_usd) })} ・ {ot('home.costScope')}</p>
    </section>
  );
}

function Daily() {
  const { ws, scope } = useShell();
  const setting = useQuery({ queryKey: qk.shell(scope), queryFn: getUiSetting, staleTime: Infinity });
  const since = setting.isSuccess ? (setting.data.home_seen_at ?? null) : undefined;
  const summary = useHomeSummary(since, since !== undefined);
  const inbox = useInbox();
  const marked = useRef(false);
  useEffect(() => {
    if (!summary.isSuccess || marked.current) return;
    marked.current = true;
    void patchUiSetting({ home_seen_at: summary.data.until }).catch(() => { /* next visit shows a longer span */ });
  }, [summary.isSuccess, summary.data]);
  const w = dayWindows(new Date());
  const today = useWindow(w.today.since, undefined);
  const yesterday = useWindow(w.yesterday.since, w.yesterday.until);
  const s = summary.data;
  const top = (inbox.data?.items ?? []).slice(0, 5);
  return (
    <div className="oaui-home">
      {s && (
        <p className="oaui-muted" data-since={s.since}>
          {ot('home.since', { since: formatStamp(s.since) })}：{ot('home.completed')} <b data-summary-count="completed">{s.completed.count}</b> ・
          {ot('home.decisions')} <b data-summary-count="decisions">{s.decisions.count}</b> ・ {ot('home.issues')} <b data-summary-count="issues">{s.issues.count}</b>
        </p>
      )}
      <div className="oaui-days">
        <DayColumn label={ot('home.today')} s={today.data} day="today" />
        <DayColumn label={ot('home.yesterday')} s={yesterday.data} day="yesterday" />
      </div>
      <section>
        <h3 className="oaui-cat">{ot('home.waiting')}</h3>
        <ul className="oaui-inbox">
          {top.map((it) => {
            const to = placeOf(ws, it);
            return (
              <li key={it.id} data-home-item={it.id}>
                <span className={`oaui-tag kind-${it.kind}`}>{ot(`inbox.kind.${it.kind}` as OtKey)}</span>
                <span className="oaui-inbox-what oaui-ellipsis">{to ? <Link href={to}>{it.summary.what}</Link> : it.summary.what}</span>
                <span className="oaui-muted oaui-ellipsis">{it.summary.where}</span>
                <span />
                <span className="oaui-mono oaui-wait">{age(it.waiting_since)}</span>
              </li>
            );
          })}
        </ul>
        <Link className="oaui-link" href={paths.inbox(ws)}>{ot('inbox.more', { count: inbox.data?.counts.total ?? '…' })}</Link>
      </section>
    </div>
  );
}
