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
import { dayOffset, ganttOrder, ganttWindow, shortDate } from '@/lib/oadev-ui/charts';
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

export function RangeSwitch({ pid, view }: { pid: string; view: 'metrics' | 'gantt' }) {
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

// ------------------------------------------------------------------ Gantt

export function GanttView({ pid, sel }: { pid: string; sel?: string }) {
  const { ws } = useShell();
  const [asTable, setAsTable] = useState(false);
  const range = useRange();
  const q = useMetrics(pid, range);
  const m = q.data;
  if (q.isError) return <div className="oaui-empty">{ot('screen.notFound')}</div>;
  if (!m) return <div className="oaui-skeleton" />;
  const today = m.generated_at.slice(0, 10);
  const { dated, undated } = ganttOrder(m.gantt);
  const { from, days } = ganttWindow(dated.map((d) => d.row), today, m.range_days);
  const DW = Math.max(8, Math.min(28, 900 / days));
  const width = days * DW;
  const x = (d: string | null) => { const o = dayOffset(from, d, days); return o === null ? null : o * DW; };
  const tx = (x(today) ?? 0) + DW / 2;
  const every = Math.max(1, Math.ceil(days / 12));
  const href = (tid: string) => paths.tasks(ws, pid, { view: 'gantt', range, sel: tid });
  return (
    <div className="oaui-gantt" data-gantt>
      <div className="oaui-chart-head">
        <ul className="oaui-legend">
          <li><span className="sw plan" />{ot('gantt.plan')}</li>
          <li><span className="sw" style={{ background: SLOTS[0] }} />{ot('gantt.actual')}</li>
          <li><span className="sw today" />{ot('gantt.today')}</li>
        </ul>
        {dated.length > 0 && (
          <button className="oaui-link" data-table-toggle="gantt" onClick={() => setAsTable((v) => !v)}>{asTable ? ot('metrics.chart') : ot('metrics.table')}</button>
        )}
      </div>
      {dated.length === 0 ? <p className="oaui-muted">{ot('metrics.empty')}</p> : asTable ? (
        <table className="oaui-table" data-gantt-table>
          <thead><tr><th>{ot('wbs.title')}</th><th>{ot('dates.planned_start')}</th><th>{ot('dates.due_date')}</th><th>{ot('gantt.actual')}</th><th>{ot('wbs.status')}</th></tr></thead>
          <tbody>{dated.map(({ row: r, depth }) => (
            <tr key={r.task_id}>
              <td style={{ paddingLeft: 8 + depth * 14 }}><Link href={href(r.task_id)} scroll={false}>{r.title}</Link></td>
              <td className="oaui-mono">{r.planned_start ?? '—'}</td>
              <td className="oaui-mono">{r.due_date ?? '—'}{r.overdue ? ` ${ot('gantt.overdue')}` : ''}</td>
              <td className="oaui-mono">{r.started_at?.slice(0, 10) ?? '—'}〜{r.completed_at?.slice(0, 10) ?? ''}</td>
              <td>{label('status', r.status)}</td>
            </tr>
          ))}</tbody>
        </table>
      ) : (
        <div className="oaui-gantt-grid">
          <div className="oaui-gantt-head" />
          <svg className="oaui-gantt-scale" width={width} height={20}>
            {Array.from({ length: days }, (_, i) => i).filter((i) => i % every === 0).map((i) => (
              <text key={i} x={i * DW + 2} y={14}>{shortDate(new Date(Date.parse(`${from}T00:00:00Z`) + i * 86_400_000).toISOString())}</text>
            ))}
          </svg>
          {dated.map(({ row: r, depth }) => {
            const ps = x(r.planned_start ?? r.due_date), pe = x(r.due_date ?? r.planned_start);
            const as = x(r.started_at), ae = x(r.completed_at ?? (r.started_at ? today : null));
            const info = `${ot('gantt.plan')} ${r.planned_start ?? '—'}〜${r.due_date ?? '—'} ・ ${ot('gantt.actual')} ${r.started_at?.slice(0, 10) ?? '—'}〜${r.completed_at?.slice(0, 10) ?? (r.started_at ? ot('gantt.today') : '—')}`;
            return [
              <Link key={`${r.task_id}-l`} href={href(r.task_id)} scroll={false} className={`oaui-gantt-label${sel === r.task_id ? ' sel' : ''}`}
                style={{ paddingLeft: 8 + depth * 14 }} data-gantt-row={r.task_id} title={info}>
                <span className="oaui-ellipsis">{r.title}</span>
                {r.overdue && <span className="oaui-chip danger" data-overdue>{ot('gantt.overdue')}</span>}
              </Link>,
              <svg key={`${r.task_id}-b`} width={width} height={24} className={sel === r.task_id ? 'sel' : ''} data-gantt-bars={r.task_id}>
                <title>{`${r.title}\n${info}\n${label('status', r.status)}${r.assignee ? ` ・ ${r.assignee}` : ''}`}</title>
                {ps !== null && pe !== null && (
                  <rect x={ps + 1} y={4} width={Math.max(DW - 2, pe - ps + DW - 2)} height={16} rx={3} className="oaui-gantt-plan" data-plan />
                )}
                {as !== null && ae !== null && (
                  <rect x={as + 3} y={8} width={Math.max(DW - 6, ae - as + DW - 6)} height={8} rx={2} fill={SLOTS[0]} data-actual />
                )}
                {r.overdue && pe !== null && <circle cx={pe + DW - 2} cy={12} r={4} className="oaui-gantt-overdue" />}
                <line x1={tx} x2={tx} y1={0} y2={24} className="oaui-gantt-today" />
              </svg>,
            ];
          })}
        </div>
      )}
      {undated.length > 0 && (
        <section className="oaui-gantt-undated" data-undated>
          <h3 className="oaui-cat">{ot('gantt.noDates')}（{undated.length}）</h3>
          <ul>{undated.map((r) => <li key={r.task_id}><Link href={href(r.task_id)} scroll={false}>{r.title}</Link></li>)}</ul>
        </section>
      )}
    </div>
  );
}
