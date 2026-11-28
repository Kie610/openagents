'use client';

/**
 * Charts for the metrics (spec U5 §0): plain SVG, one y-axis, a legend for two
 * or more series plus direct labels at the right end, a hover readout, and
 * "表で見る" (a table of the same rows). Series colors are the five validated
 * dark-surface slots, assigned in a fixed order; text stays in text tokens.
 */
import { useRef, useState, type ReactNode } from 'react';
import { bandPath, linePath, nearest, niceMax, shortDate, stack } from '@/lib/oadev-ui/charts';
import { countTicks } from '@/lib/oadev-ui/u9';
import { ot } from '@/lib/oadev-ui/i18n';

export const SLOTS = ['#3987e5', '#d95926', '#199e70', '#c98500', '#d55181'] as const;

export interface Series { key: string; label: string; color: string }
type Row = { date: string } & Record<string, number | string>;

const W = 640, H = 180, L = 40, R = 84, T = 10, B = 22;
const PW = W - L - R, PH = H - T - B;

function num(r: Row, k: string): number { return Number(r[k]) || 0; }

/** Push direct labels apart so they never overlap (13px apart, inside the plot). */
function spread(ys: { y: number; i: number }[]): Map<number, number> {
  const sorted = [...ys].sort((a, b) => a.y - b.y);
  for (let j = 1; j < sorted.length; j++) if (sorted[j].y - sorted[j - 1].y < 13) sorted[j].y = sorted[j - 1].y + 13;
  const over = sorted.length ? sorted[sorted.length - 1].y - (T + PH) : 0;
  if (over > 0) for (const s of sorted) s.y -= over;
  return new Map(sorted.map((s) => [s.i, s.y]));
}

export function Legend({ series }: { series: Series[] }) {
  if (series.length < 2) return null;
  return (
    <ul className="oaui-legend">
      {series.map((s) => <li key={s.key}><span className="sw" style={{ background: s.color }} />{s.label}</li>)}
    </ul>
  );
}

export function ChartFrame({ id, title, extra, table, children, empty }: {
  id: string; title: string; extra?: ReactNode; table: ReactNode; children: ReactNode; empty?: boolean;
}) {
  const [asTable, setAsTable] = useState(false);
  return (
    <section className="oaui-chart" data-chart={id}>
      <h3 className="oaui-chart-head">
        <span>{title}</span>
        {!empty && (
          <button className="oaui-link" data-table-toggle={id} onClick={() => setAsTable((v) => !v)}>
            {asTable ? ot('metrics.chart') : ot('metrics.table')}
          </button>
        )}
      </h3>
      {extra}
      {empty ? <p className="oaui-muted" data-empty={id}>{ot('metrics.empty')}</p> : asTable ? <div className="oaui-chart-table">{table}</div> : children}
    </section>
  );
}

function SeriesTable({ rows, series }: { rows: Row[]; series: Series[] }) {
  return (
    <table className="oaui-table">
      <thead><tr><th>{ot('metrics.date')}</th>{series.map((s) => <th key={s.key} className="num">{s.label}</th>)}</tr></thead>
      <tbody>{rows.map((r) => <tr key={r.date}><td className="oaui-mono">{r.date}</td>{series.map((s) => <td key={s.key} className="oaui-mono num">{num(r, s.key)}</td>)}</tr>)}</tbody>
    </table>
  );
}

function useHover(n: number, xs: number[]) {
  const ref = useRef<SVGSVGElement>(null);
  const [i, setI] = useState<number | null>(null);
  const onMove = (e: React.PointerEvent) => {
    const box = ref.current?.getBoundingClientRect();
    if (!box || !n) return;
    setI(nearest(xs, ((e.clientX - box.left) / box.width) * W));
  };
  return { ref, i, onMove, onLeave: () => setI(null) };
}

function Axis({ ticks, y, rows, xs }: { ticks: number[]; y: (v: number) => number; rows: Row[]; xs: number[] }) {
  const every = Math.max(1, Math.ceil(rows.length / 7));
  return (
    <g className="oaui-axis">
      {ticks.map((t) => (
        <g key={t}>
          <line x1={L} x2={L + PW} y1={y(t)} y2={y(t)} className="grid" />
          <text x={L - 6} y={y(t) + 4} textAnchor="end">{t}</text>
        </g>
      ))}
      {rows.map((r, i) => (i % every === 0 || i === rows.length - 1) && (
        <text key={r.date} x={xs[i]} y={H - 6} textAnchor="middle">{shortDate(r.date)}</text>
      ))}
    </g>
  );
}

function Readout({ row, series, x }: { row: Row; series: Series[]; x: number }) {
  return (
    <div className="oaui-tip" style={{ left: `${(x / W) * 100}%` }} data-tip>
      <div className="oaui-mono">{row.date}</div>
      {series.map((s) => (
        <div key={s.key}><span className="sw" style={{ background: s.color }} />{s.label} <span className="oaui-mono">{num(row, s.key)}</span></div>
      ))}
    </div>
  );
}

/** Day series: stacked areas (CFD), a line (burndown) or bars, stacked when there are several series. */
export function DayChart({ id, title, rows, series, kind, extra, counts = false }: {
  id: string; title: string; rows: Row[]; series: Series[]; kind: 'area' | 'line' | 'bar'; extra?: ReactNode; counts?: boolean;
}) {
  const n = rows.length;
  const stacked = stack(rows.map((r) => Object.fromEntries(series.map((s) => [s.key, num(r, s.key)]))), series.map((s) => s.key));
  const max = Math.max(0, ...stacked.map((r) => r[r.length - 1]?.y1 ?? 0));
  const { top, ticks } = counts ? countTicks(max) : niceMax(max);   // U9 C: count axes take whole numbers only
  const y = (v: number) => T + PH - (v / top) * PH;
  const band = PW / Math.max(1, n);
  const xs = rows.map((_, i) => (kind === 'bar' ? L + band * (i + 0.5) : L + (n > 1 ? (i * PW) / (n - 1) : PW / 2)));
  const hover = useHover(n, xs);
  const empty = n === 0 || max === 0;
  const last = n - 1;
  const ends = spread(series.map((s, k) => ({ i: k, y: kind === 'line' ? y(stacked[last]?.[k].y1 ?? 0) : y(((stacked[last]?.[k].y0 ?? 0) + (stacked[last]?.[k].y1 ?? 0)) / 2) + 4 })));
  return (
    <ChartFrame id={id} title={title} empty={empty} table={<SeriesTable rows={rows} series={series} />}
      extra={<>{extra}<Legend series={series} /></>}>
      <div className="oaui-plot">
        <svg ref={hover.ref} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={title} onPointerMove={hover.onMove} onPointerLeave={hover.onLeave}>
          <Axis ticks={ticks} y={y} rows={rows} xs={xs} />
          {kind === 'area' && series.map((s, k) => (
            <path key={s.key} d={bandPath(xs, stacked.map((r) => y(r[k].y0)), stacked.map((r) => y(r[k].y1)))} fill={s.color} className="oaui-band" data-series={s.key} />
          ))}
          {kind === 'line' && series.map((s, k) => (
            <path key={s.key} d={linePath(xs, stacked.map((r) => y(r[k].y1 - r[k].y0)))} stroke={s.color} className="oaui-line" data-series={s.key} />
          ))}
          {kind === 'bar' && rows.map((r, i) => series.map((s, k) => {
            const v = stacked[i][k];
            if (v.y1 === v.y0) return null;
            const w = Math.max(2, Math.min(18, band - 4));
            return <rect key={`${r.date}-${s.key}`} x={xs[i] - w / 2} width={w} y={y(v.y1)} height={y(v.y0) - y(v.y1)} rx={2} fill={s.color} className="oaui-bar" />;
          }))}
          {/* direct labels at the right end, in text ink */}
          {series.map((s, k) => (
            <text key={s.key} x={L + PW + 8} y={ends.get(k)} className="oaui-endlabel">
              {s.label} {stacked[last] ? stacked[last][k].y1 - stacked[last][k].y0 : 0}
            </text>
          ))}
          {hover.i !== null && <line x1={xs[hover.i]} x2={xs[hover.i]} y1={T} y2={T + PH} className="oaui-cross" />}
          {hover.i !== null && kind === 'line' && series.map((s, k) => (
            <circle key={s.key} cx={xs[hover.i as number]} cy={y(stacked[hover.i as number][k].y1)} r={4} fill={s.color} className="oaui-dot" />
          ))}
        </svg>
        {hover.i !== null && <Readout row={rows[hover.i]} series={series} x={xs[hover.i]} />}
      </div>
    </ChartFrame>
  );
}

/** Cycle time: one dot per finished task (x = the day it finished), with the median and 85th-percentile lines. */
export function CycleChart({ points, median, p85, days, from, fmt }: {
  points: { task_id: string; title: string; completed_at: string; hours: number }[];
  median: number | null; p85: number | null; days: number; from: string; fmt: (h: number) => string;
}) {
  const { top, ticks } = niceMax(Math.max(0, ...points.map((p) => p.hours)));
  const y = (v: number) => T + PH - (v / top) * PH;
  const start = Date.parse(`${from}T00:00:00Z`);
  const xOf = (iso: string) => L + Math.max(0, Math.min(1, (Date.parse(iso) - start) / (days * 86_400_000))) * PW;
  const xs = points.map((p) => xOf(p.completed_at));
  const hover = useHover(points.length, xs);
  const dayRows: Row[] = Array.from({ length: days }, (_, i) => ({ date: new Date(start + i * 86_400_000).toISOString().slice(0, 10) }));
  const dayXs = dayRows.map((_, i) => L + ((i + 0.5) * PW) / days);
  const title = ot('metrics.cycle');
  const lines = spread([median, p85].map((v, i) => ({ i, y: y(v ?? 0) + 4 })));
  return (
    <ChartFrame id="cycle" title={title} empty={points.length === 0}
      extra={<p className="oaui-muted oaui-mono">{ot('metrics.cycleLine', { median: median != null ? fmt(median) : '—', p85: p85 != null ? fmt(p85) : '—' })}</p>}
      table={(
        <table className="oaui-table">
          <thead><tr><th>{ot('wbs.title')}</th><th>{ot('metrics.date')}</th><th className="num">h</th></tr></thead>
          <tbody>{points.map((p) => <tr key={p.task_id}><td>{p.title}</td><td className="oaui-mono">{p.completed_at.slice(0, 10)}</td><td className="oaui-mono num">{fmt(p.hours)}</td></tr>)}</tbody>
        </table>
      )}>
      <div className="oaui-plot">
        <svg ref={hover.ref} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={title} onPointerMove={hover.onMove} onPointerLeave={hover.onLeave}>
          <Axis ticks={ticks} y={y} rows={dayRows} xs={dayXs} />
          {([median, p85] as const).map((v, i) => v != null && (
            <g key={i}>
              <line x1={L} x2={L + PW} y1={y(v)} y2={y(v)} className={`oaui-ref${i ? ' dash' : ''}`} />
              <text x={L + PW + 8} y={lines.get(i)} className="oaui-endlabel">{i ? '85%' : '中央値'} {fmt(v)}</text>
            </g>
          ))}
          {points.map((p, i) => (
            <circle key={p.task_id} cx={xs[i]} cy={y(p.hours)} r={hover.i === i ? 6 : 4} fill={SLOTS[0]} className="oaui-dot" data-point={p.task_id} />
          ))}
        </svg>
        {hover.i !== null && points[hover.i] && (
          <div className="oaui-tip" style={{ left: `${(xs[hover.i] / W) * 100}%` }} data-tip>
            <div>{points[hover.i].title}</div>
            <div className="oaui-mono">{points[hover.i].completed_at.slice(0, 10)} ・ {fmt(points[hover.i].hours)}</div>
          </div>
        )}
      </div>
    </ChartFrame>
  );
}

/** Per-assignee load: one stacked horizontal bar per assignee on one count axis. */
export function LoadChart({ rows, series }: { rows: { assignee: string; [k: string]: number | string }[]; series: Series[] }) {
  const [hover, setHover] = useState<string | null>(null);
  const total = (r: (typeof rows)[number]) => series.reduce((a, s) => a + (Number(r[s.key]) || 0), 0);
  const { top, ticks } = countTicks(Math.max(0, ...rows.map(total)));
  const LW = 150, BW = W - LW - 24, RH = 22;
  const h = rows.length * RH + 24;
  const x = (v: number) => LW + (v / top) * BW;
  const title = ot('metrics.load');
  return (
    <ChartFrame id="load" title={title} empty={rows.length === 0} extra={<Legend series={series} />}
      table={(
        <table className="oaui-table">
          <thead><tr><th>{ot('wbs.assignee')}</th>{series.map((s) => <th key={s.key} className="num">{s.label}</th>)}</tr></thead>
          <tbody>{rows.map((r) => <tr key={r.assignee}><td>{r.assignee}</td>{series.map((s) => <td key={s.key} className="oaui-mono num">{Number(r[s.key]) || 0}</td>)}</tr>)}</tbody>
        </table>
      )}>
      <div className="oaui-plot">
        <svg viewBox={`0 0 ${W} ${h}`} role="img" aria-label={title}>
          <g className="oaui-axis">
            {ticks.map((t) => (
              <g key={t}><line x1={x(t)} x2={x(t)} y1={0} y2={h - 20} className="grid" /><text x={x(t)} y={h - 6} textAnchor="middle">{t}</text></g>
            ))}
          </g>
          {rows.map((r, i) => {
            let acc = 0;
            return (
              <g key={r.assignee} data-load={r.assignee} onPointerEnter={() => setHover(r.assignee)} onPointerLeave={() => setHover(null)}>
                <rect x={0} y={i * RH} width={W} height={RH} fill="transparent" />
                <text x={LW - 8} y={i * RH + 15} textAnchor="end" className="oaui-endlabel">{r.assignee.length > 20 ? `${r.assignee.slice(0, 19)}…` : r.assignee}</text>
                {series.map((s) => {
                  const v = Number(r[s.key]) || 0;
                  const x0 = x(acc);
                  acc += v;
                  return v ? <rect key={s.key} x={x0} y={i * RH + 4} width={Math.max(1, x(acc) - x0 - 2)} height={RH - 8} rx={2} fill={s.color} /> : null;
                })}
                <text x={x(acc) + 6} y={i * RH + 15} className="oaui-endlabel">{total(r)}</text>
              </g>
            );
          })}
        </svg>
        {hover && (() => {
          const r = rows.find((x2) => x2.assignee === hover);
          return r ? (
            <div className="oaui-tip" style={{ left: '40%' }} data-tip>
              <div>{r.assignee}</div>
              {series.map((s) => <div key={s.key}><span className="sw" style={{ background: s.color }} />{s.label} <span className="oaui-mono">{Number(r[s.key]) || 0}</span></div>)}
            </div>
          ) : null;
        })()}
      </div>
    </ChartFrame>
  );
}
