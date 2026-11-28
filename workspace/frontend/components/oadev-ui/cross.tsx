'use client';

/**
 * Cross-project overview (spec U5 §1): one row per project × the measured
 * columns — no KPI tiles. Each row is the same compute() as the project's
 * metrics tab; "判断待ち" is the inbox's by_project (the rail badge's source).
 * Sort and selection live in the URL: ?sort=&dir=&sel=.
 */
import Link from 'next/link';
import { useEffect } from 'react';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { getOverview } from '@/lib/oadev-ui/client';
import { sortRows, type CrossCol as Col, type CrossRow } from '@/lib/oadev-ui/charts';
import { ot, type OtKey } from '@/lib/oadev-ui/i18n';
import { qk } from '@/lib/oadev-ui/keys';
import { paths } from '@/lib/oadev-ui/routes';
import { age } from '@/lib/oadev-ui/tasks';
import { useFallbackInterval, useShell } from './shell-context';
import { useInbox } from './queries';
import { hours } from './metrics';
import { compactTokens } from '@/lib/oadev-ui/u9';

export const COLS: { key: Col; label: OtKey; num: boolean }[] = [
  { key: 'name', label: 'cross.project', num: false },
  { key: 'progress_pct', label: 'cross.progress', num: true },
  { key: 'open', label: 'cross.open', num: true },
  { key: 'in_progress', label: 'cross.wip', num: true },
  { key: 'stalled', label: 'cross.stalled', num: true },
  { key: 'inbox', label: 'cross.inbox', num: true },
  { key: 'waits', label: 'cross.waits', num: true },
  { key: 'throughput_7d', label: 'cross.throughput', num: true },
  { key: 'cycle_median_30d_hours', label: 'cross.cycle', num: true },
  { key: 'oldest_item_since', label: 'cross.oldest', num: true },
  { key: 'tokens_7d', label: 'cross.tokens', num: true },
  { key: 'last_activity', label: 'cross.last', num: true },
];

/** A wait older than this is shown in red (spec U5 §1). */
export const LONG_WAIT_MS = 72 * 3_600_000;

export function useCross(includeClosed = false) {
  const { scope } = useShell();
  const poll = useFallbackInterval(30_000);
  // U9 A-1: closed projects are out of the default overview; 「閉じたものも表示」 asks for them
  const q = useQuery({ queryKey: [...qk.overview(scope), includeClosed], queryFn: () => getOverview(includeClosed), refetchInterval: poll, staleTime: 15_000 });
  const inbox = useInbox();
  const by = inbox.data?.counts.by_project ?? {};
  const rows: CrossRow[] | undefined = q.data?.rows.map((r) => ({ ...r, inbox: by[r.project_id] ?? 0 }));
  return { ...q, rows };
}

function Cell({ r, c }: { r: CrossRow; c: Col }) {
  const now = Date.now();
  switch (c) {
    case 'name': return <>{r.name}{r.status === 'archived' && <span className="oaui-tag" data-closed-tag>{ot('close.tag')}</span>}</>;
    case 'stalled': return <span className={r.stalled ? 'warn' : ''}>{r.stalled}{r.stalled ? ` ${ot('cross.stalled')}` : ''}</span>;
    case 'waits': {
      const long = !!r.oldest_wait_since && now - Date.parse(r.oldest_wait_since) > LONG_WAIT_MS;
      return <span className={long ? 'danger' : ''} data-long-wait={long || undefined}>{r.waits}{r.oldest_wait_since ? `（${age(r.oldest_wait_since)}）` : ''}</span>;
    }
    case 'cycle_median_30d_hours': return <>{r.cycle_median_30d_hours != null ? hours(r.cycle_median_30d_hours) : '—'}</>;
    case 'oldest_item_since': return <>{r.oldest_item_since ? age(r.oldest_item_since) : '—'}</>;
    case 'last_activity': return <>{r.last_activity ? age(r.last_activity) : '—'}</>;
    case 'progress_pct': return r.progress_pct == null ? <span title={ot('cross.progressNone')}>—</span> : (
      <span title={ot('w1.rollupHelp', { counted: r.progress_counted ?? 0, excluded: r.progress_excluded ?? 0 })} data-progress={r.progress_pct}>{r.progress_pct}%</span>
    );
    case 'tokens_7d': return <span title={String(r.tokens_7d)}>{compactTokens(r.tokens_7d)}</span>;
    default: return <>{r[c] as number}</>;
  }
}

/** /w/{ws}/overview (U5) is now the home's first tab: keep the link working. */
export function CrossScreen() {
  const { ws } = useShell();
  const router = useRouter();
  const params = useSearchParams();
  useEffect(() => { router.replace(`${paths.home(ws)}${params.size ? `?${params}` : ''}`); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return <div className="oaui-screen"><div className="oaui-skeleton" /></div>;
}

export function CrossTable() {
  const { ws } = useShell();
  const router = useRouter();
  const pathname = usePathname() || paths.home(ws);
  const params = useSearchParams();
  const sort = (COLS.find((c) => c.key === params.get('sort'))?.key ?? 'name') as Col;
  const dir = params.get('dir') === 'desc' ? 'desc' : 'asc';
  const sel = params.get('sel') || undefined;
  const showClosed = params.get('closed') === '1';
  const q = useCross(showClosed);
  const set = (next: Record<string, string | undefined>) => {
    const p = new URLSearchParams(params);
    for (const [k, v] of Object.entries(next)) { if (v) p.set(k, v); else p.delete(k); }
    router.replace(`${pathname}${p.size ? `?${p}` : ''}`, { scroll: false });
  };
  const rows = q.rows ? sortRows(q.rows, sort, dir) : undefined;
  return (
    <>
      <div className="oaui-toolbar">
        <label className="oaui-check"><input type="checkbox" checked={showClosed} onChange={(e) => set({ closed: e.target.checked ? '1' : undefined })} data-show-closed />{ot('cross.showClosed')}</label>
        <span className="oaui-muted">{ot('cross.periods')}</span>
      </div>
      {q.isError ? <div className="oaui-empty">{ot('col2.loadFailed')}</div> : !rows ? <div className="oaui-skeleton" /> : rows.length === 0 ? (
        <div className="oaui-empty">{ot('cross.empty')}</div>
      ) : (
        <div className="oaui-cross-wrap">
          <table className="oaui-table oaui-cross" data-cross>
            <thead>
              <tr>
                {COLS.map((c) => (
                  <th key={c.key} className={c.num ? 'num' : ''} aria-sort={sort === c.key ? (dir === 'asc' ? 'ascending' : 'descending') : 'none'}>
                    <button className="oaui-sort" data-sort={c.key}
                      onClick={() => set({ sort: c.key, dir: sort === c.key && dir === 'asc' ? 'desc' : c.num && sort !== c.key ? 'desc' : 'asc' })}>
                      {ot(c.label)}{sort === c.key ? (dir === 'asc' ? ' ▲' : ' ▼') : ''}
                    </button>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.project_id} className={sel === r.project_id ? 'sel' : ''} data-cross-row={r.project_id}
                  onClick={() => set({ sel: r.project_id })}
                  onDoubleClick={() => router.push(paths.tasks(ws, r.project_id, { view: 'metrics' }))}>
                  {COLS.map((c) => (
                    <td key={c.key} className={c.num ? 'oaui-mono num' : ''} data-col={c.key}><Cell r={r} c={c.key} /></td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

/** Right panel for a selected row: the same numbers, and the way into the project's metrics. */
export function CrossPanel() {
  const { ws } = useShell();
  const sel = useSearchParams().get('sel');
  const q = useCross();
  const r = q.rows?.find((x) => x.project_id === sel);
  if (!r) return <div className="oaui-panel-body">{q.isLoading ? <div className="oaui-skeleton" /> : null}</div>;
  return (
    <div className="oaui-panel-body" data-cross-panel={r.project_id}>
      <p className="oaui-panel-title">{r.name}</p>
      <table className="oaui-table oaui-kv">
        <tbody>
          {COLS.filter((c) => c.key !== 'name').map((c) => (
            <tr key={c.key}><th>{ot(c.label)}</th><td className="oaui-mono num"><Cell r={r} c={c.key} /></td></tr>
          ))}
        </tbody>
      </table>
      <p><Link className="oaui-btn" data-open-metrics href={paths.tasks(ws, r.project_id, { view: 'metrics' })}>{ot('cross.openMetrics')}</Link></p>
      <p><Link className="oaui-link" href={paths.project(ws, r.project_id)}>{ot('screen.overview')}</Link></p>
    </div>
  );
}
