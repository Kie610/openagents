'use client';

/**
 * Home (spec U2 §2): "since you last looked" — done tasks, decisions, new
 * Issues, cost — then the oldest waits of the inbox. "Last looked" is
 * oadev_ui.home_seen_at (the same on every device); it moves to now once the
 * summary has been shown.
 */
import Link from 'next/link';
import { useEffect, useRef } from 'react';
import { useQuery } from '@tanstack/react-query';
import { getUiSetting, patchUiSetting } from '@/lib/oadev-ui/client';
import { formatStamp } from '@/lib/oadev-ui/format';
import { ot, type OtKey } from '@/lib/oadev-ui/i18n';
import { qk } from '@/lib/oadev-ui/keys';
import { paths } from '@/lib/oadev-ui/routes';
import { age } from '@/lib/oadev-ui/tasks';
import { useShell } from './shell-context';
import { useHomeSummary, useInbox } from './queries';
import { placeOf } from './inbox';

export function HomeScreen() {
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

  const s = summary.data;
  const top = (inbox.data?.items ?? []).slice(0, 5);
  return (
    <div className="oaui-screen">
      <div className="oaui-center-head">{ot('screen.home')}</div>
      <div className="oaui-home">
        {s && <p className="oaui-muted" data-since={s.since}>{ot('home.since', { since: formatStamp(s.since) })}</p>}
        {!s ? <div className="oaui-skeleton" /> : (
          <div className="oaui-summary">
            {([
              ['completed', s.completed.count, s.completed.items.map((i) => ({ key: i.id, text: i.title, href: paths.task(ws, i.project_id, i.id) }))],
              ['decisions', s.decisions.count, s.decisions.items.map((d, n) => ({ key: `${d.kind}-${n}`, text: `${d.what}（${d.result}）`, href: null }))],
              ['issues', s.issues.count, s.issues.items.map((i) => ({ key: i.id, text: `${i.number ? `#${i.number} ` : ''}${i.title}`, href: null }))],
            ] as const).map(([k, n, list]) => (
              <section key={k} data-summary={k}>
                <h3><span>{ot(`home.${k}` as OtKey)}</span></h3>
                <div className="n" data-summary-count={k}>{n}</div>
                <ul>{list.length === 0 ? <li className="oaui-muted">{ot('home.nothing')}</li>
                  : list.map((x) => <li key={x.key} className="oaui-ellipsis">{x.href ? <Link href={x.href}>{x.text}</Link> : x.text}</li>)}</ul>
              </section>
            ))}
            <section data-summary="cost">
              <h3><span>{ot('home.cost')}</span></h3>
              <div className="n">{s.cost.input_tokens + s.cost.output_tokens}</div>
              <ul>
                <li>{ot('home.tokens', { input: s.cost.input_tokens, output: s.cost.output_tokens })}</li>
                <li>{s.cost.reported_usd != null ? ot('home.usd', { usd: s.cost.reported_usd }) : ot('home.noUsd')}</li>
              </ul>
            </section>
          </div>
        )}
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
          <Link className="oaui-link" href={paths.inbox(ws)}>{ot('inbox.more', { count: inbox.data?.counts.total ?? 0 })}</Link>
        </section>
      </div>
    </div>
  );
}
