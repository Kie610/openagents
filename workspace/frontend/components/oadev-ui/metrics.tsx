'use client';

/**
 * Project metrics and Gantt (spec U5 §2-3). Both read GET /projects/{pid}/metrics
 * — the only source; the cross-project overview rows come from the same function.
 * Nothing here is estimated: every number is rebuilt from recorded times.
 */
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { getMetrics, type Metrics, type Range } from '@/lib/oadev-ui/client';
import { formatSpan } from '@/lib/oadev-ui/format';
import { compactTokens, formatDuration, formatUsd, periodLabel } from '@/lib/oadev-ui/u9';
import { ot, type OtKey } from '@/lib/oadev-ui/i18n';
import { qk } from '@/lib/oadev-ui/keys';
import { paths } from '@/lib/oadev-ui/routes';
import { age, label } from '@/lib/oadev-ui/tasks';
import { useState } from 'react';
import { useFallbackInterval, useShell } from './shell-context';
import { CycleChart, DayChart, LoadChart, SLOTS, type Series } from './charts';
import { Vital } from './instruments';
import { agingItems, weekly } from '@/lib/oadev-ui/u10';

export const RANGES: readonly Range[] = ['14d', '30d', '90d'];

export function useRange(): Range {
  const r = useSearchParams().get('range');
  return (RANGES as readonly string[]).includes(r || '') ? (r as Range) : '30d';
}

export function useMetrics(pid: string, range: Range) {
  const { scope } = useShell();
  const poll = useFallbackInterval(30_000);
  return useQuery({ queryKey: qk.metrics(scope, pid, range), queryFn: () => getMetrics(pid, range), refetchInterval: poll, staleTime: 15_000 });
}

/** U9 B-9: 45分 / 2h 15m / 3.2日 */
export const hours = (h: number) => formatDuration(h);

export function RangeSwitch({ pid, view }: { pid: string; view: 'metrics' }) {
  const { ws } = useShell();
  const router = useRouter();
  const range = useRange();
  return (
    <span className="oaui-range" role="group" aria-label={ot('metrics.range')}>
      {RANGES.map((r) => (
        <button key={r} className={r === range ? 'on' : ''} aria-pressed={r === range} data-range={r}
          onClick={() => router.replace(paths.tasks(ws, pid, { view, range: r }), { scroll: false })}>{r}</button>
      ))}
    </span>
  );
}

const CFD: Series[] = [
  { key: 'done', label: '完了', color: SLOTS[2] },
  { key: 'in_progress', label: '進行', color: SLOTS[0] },
  { key: 'accepted', label: '受諾', color: SLOTS[3] },
  { key: 'requested', label: '依頼', color: SLOTS[1] },
];
const LOAD: Series[] = [
  { key: 'in_progress', label: '進行', color: SLOTS[0] },
  { key: 'accepted', label: '受諾', color: SLOTS[3] },
  { key: 'requested', label: '依頼', color: SLOTS[1] },
];

function NowRow({ m }: { m: Metrics }) {
  const { wip, waits, age: a } = m.now;
  const h = (v: number | null) => (v == null ? '—' : hours(v));
  return (
    <table className="oaui-table oaui-now" data-now>
      <thead>
        <tr><th>{ot('metrics.wip')}</th><th>{ot('metrics.waits')}</th><th>{ot('metrics.age')}</th><th>{ot('cross.stalled')}</th></tr>
      </thead>
      <tbody>
        <tr>
          <td className="oaui-mono" data-now-wip>{wip.requested} / {wip.accepted} / {wip.in_progress}</td>
          <td className="oaui-mono" data-now-waits>{waits.count}{waits.oldest_since ? `（${age(waits.oldest_since)}）` : ''}</td>
          <td className="oaui-mono" data-now-age>{h(a.median)} / {h(a.p85)} / {h(a.max)}</td>
          <td className={`oaui-mono${m.now.stalled ? ' warn' : ''}`} data-now-stalled>{m.now.stalled}</td>
        </tr>
      </tbody>
    </table>
  );
}

/**
 * U10 M1 「フロー計器室」: the Kanban Guide figures as instruments on top — WIP against a guide (assignees × 2),
 * throughput per week, cycle time 50 % / 85 %, the oldest item in progress against the 85 % line.
 */
function FlowGauges({ m }: { m: Metrics }) {
  const w = m.now.wip;
  const wip = w.accepted + w.in_progress;
  const people = new Set(m.gantt.filter((g) => ['accepted', 'in_progress'].includes(g.status) && g.assignee).map((g) => g.assignee)).size;
  const guide = Math.max(1, people) * 2;
  const weeks = weekly(m.throughput);
  const avg = weeks.length ? Math.round((weeks.reduce((n, x) => n + x.done, 0) / weeks.length) * 10) / 10 : 0;
  const oldest = agingItems(m.gantt, Date.now())[0];
  const p85 = m.cycle.p85;
  return (
    <div className="oaui-vitals oaui-gauges" data-gauges>
      <Vital id="wip" label={ot('m1.wip')} value={wip} unit={ot('h1.unitItems')} tone={wip > guide ? 'warn' : undefined}
        note={ot('m1.wipGuide', { n: guide })} />
      <Vital id="throughput" label={ot('m1.throughput')} value={weeks.length ? weeks[weeks.length - 1].done : 0} unit={ot('m1.perWeek')}
        note={ot('m1.throughputAvg', { avg })} />
      <Vital id="cycle" label={ot('m1.cycle')} value={m.cycle.points.length} unit={ot('h1.unitItems')}
        note={ot('metrics.medianP85', { median: m.cycle.median != null ? hours(m.cycle.median) : '—', p85: p85 != null ? hours(p85) : '—' })} />
      <Vital id="age" label={ot('m1.age')} value={oldest ? Math.round(oldest.hours * 10) / 10 : 0} unit="h"
        tone={oldest && p85 != null && oldest.hours > p85 * 2 ? 'bad' : oldest && p85 != null && oldest.hours > p85 ? 'warn' : undefined}
        note={oldest ? ot('m1.ageOldest', { title: oldest.title.slice(0, 24) }) : ot('metrics.empty')} />
    </div>
  );
}

/** Work items in progress by age, oldest first, against the 85 % line of the cycle time (red only well past it). */
function AgingPanel({ m, pid, range }: { m: Metrics; pid: string; range: string }) {
  const { ws } = useShell();
  const items = agingItems(m.gantt, Date.now()).slice(0, 10);
  const p85 = m.cycle.p85;
  const max = Math.max(1, ...(items.map((i) => i.hours)), (p85 ?? 0) * 1.2);
  return (
    <section className="oaui-chart" data-chart="aging">
      <h3 className="oaui-chart-head"><span>{ot('m1.aging')}</span>{p85 != null && <span className="oaui-muted oaui-mono">{ot('m1.p85line', { v: hours(p85) })}</span>}</h3>
      {items.length === 0 ? <p className="oaui-muted">{ot('metrics.empty')}</p> : (
        <ul className="oaui-aging">
          {items.map((i) => {
            const tone = p85 != null && i.hours > p85 * 2 ? 'bad' : p85 != null && i.hours > p85 ? 'warn' : '';
            return (
              <li key={i.id} data-aging={i.id} className={tone}>
                <Link href={paths.tasks(ws, pid, { view: 'metrics', range: range as never, sel: i.id })} scroll={false} className="oaui-ellipsis">{i.title}</Link>
                <span className="oaui-aging-bar"><span style={{ width: `${(i.hours / max) * 100}%` }} />{p85 != null && <i style={{ left: `${(p85 / max) * 100}%` }} />}</span>
                <span className="oaui-mono">{hours(i.hours)}</span>
              </li>
            );
          })}
        </ul>
      )}
      <p className="oaui-read">{ot('m1.readAging')}</p>
    </section>
  );
}

export function MetricsView({ pid }: { pid: string }) {
  const { ws } = useShell();
  const range = useRange();
  const q = useMetrics(pid, range);
  const m = q.data;
  if (q.isError) return <div className="oaui-empty">{ot('screen.notFound')}</div>;
  if (!m) return <div className="oaui-skeleton" />;
  const from = m.cfd[0]?.date ?? new Date().toISOString().slice(0, 10);
  const waits = [...m.now.waits.items].sort((a, b) => (a.since ?? '').localeCompare(b.since ?? ''));
  return (
    <div className="oaui-metrics" data-metrics={range}>
      {m.period && <p className="oaui-muted oaui-period" data-period>{ot('period.of', { label: periodLabel(m.period) })}</p>}
      <FlowGauges m={m} />
      <section className="oaui-chart">
        <h3 className="oaui-chart-head"><span>{ot('metrics.now')}</span></h3>
        <NowRow m={m} />
      </section>
      <DayChart id="cfd" title={ot('metrics.cfd')} rows={m.cfd} series={CFD} kind="area" counts />
      <p className="oaui-read" data-read="cfd">{ot('m1.readCfd')}</p>
      <DayChart id="burndown" title={ot('metrics.burndown')} rows={m.burndown} series={[{ key: 'remaining', label: '残り', color: SLOTS[0] }]} kind="line" counts />
      <DayChart id="throughput" title={ot('metrics.throughput')} rows={m.throughput} series={[{ key: 'done', label: '完了', color: SLOTS[2] }]} kind="bar" counts />
      <CycleChart points={m.cycle.points} median={m.cycle.median} p85={m.cycle.p85} days={m.range_days} from={from} fmt={hours} />
      <p className="oaui-read" data-read="cycle">{ot('m1.readCycle')}</p>
      <AgingPanel m={m} pid={pid} range={range} />
      <section className="oaui-chart" data-chart="waits">
        <h3 className="oaui-chart-head"><span>{ot('metrics.waits')}</span></h3>
        {waits.length === 0 ? <p className="oaui-muted" data-empty="waits">{ot('metrics.empty')}</p> : (
          <table className="oaui-table">
            <tbody>
              {waits.map((w, i) => (
                <tr key={`${w.kind}-${w.task_id ?? i}`} data-wait={w.kind}>
                  <td>{ot(`metrics.waitKind.${w.kind}` as OtKey)}</td>
                  <td>{w.task_id ? <Link href={paths.tasks(ws, pid, { view: 'metrics', range, sel: w.task_id })} scroll={false}>{w.title}</Link> : w.title}</td>
                  <td className="oaui-mono num">{age(w.since)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
      <LoadChart rows={m.load} series={LOAD} />
      <DayChart id="cost" title={ot('metrics.cost')} kind="bar"
        rows={m.cost.map((c) => ({ ...c }))}
        series={[{ key: 'input_tokens', label: ot('metrics.input'), color: SLOTS[0] }, { key: 'output_tokens', label: ot('metrics.output'), color: SLOTS[1] }]}
        extra={<p className="oaui-muted" data-usd title={m.cost_totals ? `${m.cost_totals.input_tokens} / ${m.cost_totals.output_tokens}` : ''}>
          {m.cost_totals ? `${ot('cost.tokens', { input: compactTokens(m.cost_totals.input_tokens), output: compactTokens(m.cost_totals.output_tokens) })} ・ ` : ''}
          {ot('cost.reported', { usd: formatUsd(m.cost_reported_usd) })}
        </p>} />
    </div>
  );
}

