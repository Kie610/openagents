'use client';

/**
 * U10 W1 「タイムライン主役」: the WBS as one piece — a title column on the left (WBS code + title +
 * progress %, then 親・担当・状態・期間・先行) joined to a shared time axis on the right.
 *
 * - P1 a double bar: the planned period light, the progress dark from the left by the % (no second bar)
 * - P2 the % is always written next to the title
 * - P3 only an overdue unfinished row gets a red outline
 * - P4 a zero-length task is a diamond, 0 % or 100 %
 * - P5 a red line for today
 * - a parent is a summary bar (a thin band with triangles at both ends) over its children's span, its % the
 *   duration-weighted mean of the children (R1, R2: undated children and milestones left out, counted in the tooltip)
 * - a row without dates keeps its title and says 「日付未設定」 (no bar)
 * - R4 a nested parent's % is R1 over every real task below it (not a mean of means)
 * - L3 a parent row is bold on its own background, with ▼／▶ to show or hide what is below it
 * - I2 the state is an icon right before the title, told apart by shape (not colour alone)
 */
import Link from 'next/link';
import { useState } from 'react';
import { ChevronDown, ChevronRight, Circle, CircleCheck, CircleDot, Clock, TriangleAlert } from 'lucide-react';
import { useSearchParams } from 'next/navigation';
import { ot, type OtKey } from '@/lib/oadev-ui/i18n';
import { paths } from '@/lib/oadev-ui/routes';
import { shortDate } from '@/lib/oadev-ui/charts';
import { label } from '@/lib/oadev-ui/tasks';
import { barSpan, hiddenRows, timelineRows, timelineWindow, weekend, type TimelineRow } from '@/lib/oadev-ui/u10';
import { useShell } from './shell-context';
import { useMetrics } from './metrics';

const STAGE_TONE: Record<string, string> = { verified: 'done', awaiting: 'await', in_progress: 'prog', accepted: 'todo', todo: 'todo' };

function tone(x: TimelineRow): string {
  if (x.row.stage) return STAGE_TONE[x.row.stage] ?? 'todo';
  return x.row.status === 'done' ? 'done' : x.row.status === 'in_progress' ? 'prog' : 'todo';
}

function stateText(x: TimelineRow): string {
  if (x.summary) return ot('w1.children', { n: x.children.length });
  return x.row.stage ? ot(`stage2.${x.row.stage}` as OtKey) : label('status', x.row.status);
}

/** I2: one shape per state (done ✓, awaiting the check, in progress, not started, late) */
function StateIcon({ x }: { x: TimelineRow }) {
  if (x.summary) return null;
  const t = tone(x);
  const [Icon, key] = x.overdue ? [TriangleAlert, 'late'] : t === 'done' ? [CircleCheck, 'done'] : t === 'await' ? [Clock, 'await']
    : t === 'prog' ? [CircleDot, 'prog'] : [Circle, 'todo'];
  return <Icon size={13} className={`oaui-tl-icon ${key}`} aria-label={stateText(x)} data-state-icon={key} />;
}

export function WbsTimeline({ pid }: { pid: string }) {
  const { ws } = useShell();
  const params = useSearchParams();
  const sel = params.get('sel') || undefined;
  const q = useMetrics(pid, '30d');
  const [collapsed, setCollapsed] = useState<Set<string>>(() => new Set());
  if (q.isError) return <div className="oaui-empty">{ot('screen.notFound')}</div>;
  if (!q.data) return <div className="oaui-skeleton" />;
  const today = new Date().toISOString().slice(0, 10);
  const rows = timelineRows(q.data.gantt, today);
  if (!rows.length) return <div className="oaui-empty">{ot('board.empty')}</div>;
  const win = timelineWindow(rows, today);
  const hidden = hiddenRows(rows, collapsed);
  const toggle = (id: string) => setCollapsed((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const pct = (d: number) => `${(d / win.days) * 100}%`;
  const todayAt = (Date.parse(`${today}T00:00:00Z`) - Date.parse(`${win.from}T00:00:00Z`)) / 86_400_000 + 0.5;
  const days = Array.from({ length: win.days }, (_, i) => new Date(Date.parse(`${win.from}T00:00:00Z`) + i * 86_400_000).toISOString().slice(0, 10));
  const href = (tid: string) => `${paths.tasks(ws, pid, { view: 'wbs', sel: tid })}`;
  return (
    <div className="oaui-tl" data-timeline style={{ ['--tl-days' as string]: win.days }}>
      <div className="oaui-tl-legend oaui-muted">{ot('w1.legend')}</div>
      <div className="oaui-tl-grid">
        <div className="oaui-tl-row oaui-tl-head">
          <div className="oaui-tl-title">{ot('w1.titleCol')}</div>
          <div className="oaui-tl-bars">
            {days.map((d, i) => (
              <span key={d} className={`oaui-tl-day${weekend(win.from, i) ? ' we' : ''}${d === today ? ' today' : ''}`}
                style={{ left: pct(i), width: pct(1) }}>{d.slice(8) === '01' || i === 0 || new Date(`${d}T00:00:00Z`).getUTCDay() === 1 ? shortDate(d) : Number(d.slice(8))}</span>
            ))}
          </div>
        </div>
        {rows.filter((x) => !hidden.has(x.row.task_id)).map((x) => {
          const span = barSpan(win.from, x.start, x.end);
          const t = tone(x);
          return (
            <div key={x.row.task_id} className={`oaui-tl-row${sel === x.row.task_id ? ' sel' : ''}${x.summary ? ' summary' : ''}`}
              data-tl-row={x.code} data-tl-task={x.row.task_id}>
              <div className="oaui-tl-title" style={{ paddingLeft: 8 + x.depth * 14 }}>
                <div className="oaui-tl-line1">
                  {x.depth > 0 && <span className="oaui-tl-branch" aria-hidden>└</span>}
                  {x.summary && (
                    <button type="button" className="oaui-tl-toggle" onClick={() => toggle(x.row.task_id)} data-tl-toggle={x.code}
                      aria-expanded={!collapsed.has(x.row.task_id)} aria-label={ot(collapsed.has(x.row.task_id) ? 'w1.expand' : 'w1.collapse')}>
                      {collapsed.has(x.row.task_id) ? <ChevronRight size={13} /> : <ChevronDown size={13} />}
                    </button>
                  )}
                  <span className="oaui-tl-code">{x.code}</span>
                  <StateIcon x={x} />
                  <Link href={href(x.row.task_id)} scroll={false} className="oaui-ellipsis oaui-tl-name">{x.row.title}</Link>
                  <span className="oaui-tl-pct" data-pct={x.pct ?? ''}
                    title={x.summary ? ot('w1.rollupHelp', { counted: x.counted, excluded: x.excluded }) : undefined}>
                    {x.pct === null ? '—' : `${x.pct}%`}
                  </span>
                </div>
                <div className="oaui-tl-line2 oaui-ellipsis">
                  {[x.parent ? ot('w1.parent', { name: x.parent.title }) : ot('w1.top'),
                    x.summary ? null : (x.row.assignee || '—'),
                    stateText(x),
                    x.start && x.end ? ot('w1.period', { from: shortDate(x.start), to: shortDate(x.end) }) : ot('w1.undated'),
                    x.after.length ? ot('w1.after', { codes: x.after.join(', ') }) : null,
                  ].filter(Boolean).join(' · ')}
                </div>
              </div>
              <div className="oaui-tl-bars">
                {days.map((d, i) => weekend(win.from, i) ? <span key={d} className="oaui-tl-we" style={{ left: pct(i), width: pct(1) }} /> : null)}
                {span && x.milestone && (
                  <span className={`oaui-tl-diamond ${t}${x.pct === 100 ? ' full' : ''}`} style={{ left: `calc(${pct(span.left + 0.5)} - 6px)` }} data-milestone />
                )}
                {span && !x.milestone && x.summary && (
                  <span className={`oaui-tl-sum${x.overdue ? ' late' : ''}`} style={{ left: pct(span.left), width: pct(span.width) }} data-bar="summary">
                    <span className="oaui-tl-sum-fill" style={{ width: `${x.pct ?? 0}%` }} />
                  </span>
                )}
                {span && !x.milestone && !x.summary && (
                  <span className={`oaui-tl-bar ${t}${x.overdue ? ' late' : ''}`} style={{ left: pct(span.left), width: pct(span.width) }}
                    data-bar="task" data-left={span.left} data-width={span.width}>
                    <span className="oaui-tl-fill" style={{ width: `${x.pct ?? 0}%` }} />
                  </span>
                )}
              </div>
            </div>
          );
        })}
        <span className="oaui-tl-today" style={{ left: `calc(308px + (100% - 308px) * ${todayAt / win.days})` }} aria-label={ot('w1.today')} data-today />
      </div>
    </div>
  );
}
