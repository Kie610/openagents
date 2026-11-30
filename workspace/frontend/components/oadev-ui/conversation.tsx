'use client';

/**
 * A conversation (spec §1): chat posts, agents' intermediate steps folded into
 * one line, approval cards in the flow, the recipient preview above the
 * composer, delivery chips on one's own posts, threads from a post, and the
 * entry to "request a task". Enter sends, Shift+Enter breaks the line, and
 * Enter while an IME is composing never sends.
 */
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { MessageSquareText, MoreHorizontal, Paperclip, Pin, Plus, SmilePlus } from 'lucide-react';
import { MarkdownContent } from '@/components/chat/markdown-content';
import { parseAppLink, splitLinkLines } from '@/lib/oadev-ui/u17';
import { LinkCard, useLinkContext, useLinkHooks } from './link-cards';
import { useOrg } from './org-chart';
import { repliesAsTeam } from '@/lib/oadev-ui/u19';
import { applyPin, canPinMore, pinnedIds, PIN_LIMIT, type PinRow } from '@/lib/oadev-ui/u21';
import { anchorOf, isAtHead, restoreAnchor } from '@/lib/oadev-ui/u24';
import { applyMention, bySection, mentionAt, rankMentions, type MentionCandidate } from '@/lib/oadev-ui/u22';
import { MentionPicker } from './mention-picker';
import { MentionTextarea } from './mention-textarea';
import { PinsBar } from './pins-ui';
import { NotifySettings } from './notify-settings';
import {
  createThread, decideApproval, markSignalsRead, getReactions, listPins, setPin, getThreadRoot, loadHistory, sendComposed, recallPost, setReaction, isShownMessage, routingPreview, send, sidebarChannels, type RoutingPreview, type TeamCall, attachmentName, attachmentsOf, uploadAttachment,
} from '@/lib/oadev-ui/client';
import { formatStamp } from '@/lib/oadev-ui/format';
import { ot } from '@/lib/oadev-ui/i18n';
import { qk } from '@/lib/oadev-ui/keys';
import { mergeEvents, recalledIds, type Conversation as Conv } from '@/lib/oadev-ui/messages';
import { paths } from '@/lib/oadev-ui/routes';
import { label } from '@/lib/oadev-ui/tasks';
import { foldActivity, type FlowItem } from '@/lib/oadev-ui/flow';
import type { ONMEvent } from '@/lib/types';
import { useShell } from './shell-context';
import { useApproval, useConversation, useDiscover, useInbox, useProjectDetail, useRoutingOf, useSidebar, useTeamNames } from './queries';
import { canReact, canRecall, mentionColorOf, messageLink, replyOf, replyPrefix, type MentionNames, type Reaction } from '@/lib/oadev-ui/u14';
import { MessageMenu, ReactionRow, ReplyCite, type MenuActions } from './message-menu';
import { authorHandle, ThreadChip, ThreadDialog } from './thread-ui';
import { QuoteCard } from './quote-ui';
import { composeContent, parseMessageLink, quoteOf, quotesOf, splitQuoted, type QuoteRef } from '@/lib/oadev-ui/u15';
import { copyText } from '@/lib/oadev-ui/clipboard';
import { channelName, splitOps } from '@/lib/oadev-ui/u9';
import { groupPosts, type SpeakerKind } from '@/lib/oadev-ui/u11';
import { Avatar } from './avatar';
import { PendingFiles, PostAttachments, type PendingFile } from './attachments';
import { ChannelName } from './skel';
import { ClosedBanner } from './retro';
import { errorText } from './task-actions';

function senderOf(e: ONMEvent): { name: string; human: boolean; kind: SpeakerKind } {
  const p = (e.payload || {}) as Record<string, unknown>;
  const human = e.source.startsWith('human:');
  const kind: SpeakerKind = human ? 'human' : e.source.startsWith('system:') ? 'system' : 'agent';
  return { name: (p.sender_name as string) || e.source.replace(/^(openagents:|human:|system:)/, ''), human, kind };
}

function DeliveryChip({ eventId }: { eventId: string }) {
  const r = useRoutingOf(eventId, true);
  if (!r.data) return null;
  const held = r.data.holds.filter((h) => !h.released_at).map((h) => h.agent);
  return (
    <span className="oaui-delivery" data-delivery>
      {r.data.woke_nobody ? ot('chat.deliveredNobody') : `${ot('chat.delivered')}: ${r.data.target_agents.join('、')}`}
      {held.length > 0 && <span className="oaui-chip warn">{ot('chat.held')}: {held.join('、')}</span>}
      {(r.data.offline ?? []).length > 0 && <span className="oaui-chip warn" data-offline>{ot('chat.offline', { names: (r.data.offline ?? []).join('、') })}</span>}
      {(r.data.unknown ?? []).length > 0 && <span className="oaui-chip warn" data-unknown>{ot('chat.unknownAgent', { names: (r.data.unknown ?? []).join('、') })}</span>}
    </span>
  );
}

function ApprovalCard({ e }: { e: ONMEvent }) {
  const a0 = (((e.payload || {}) as Record<string, unknown>).approval || {}) as { id?: string; action?: string; requested_by?: string; status?: string; details?: unknown };
  const live = useApproval(a0.id);
  const qc = useQueryClient();
  const { scope } = useShell();
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState('');
  const status = live.data?.status ?? a0.status ?? 'pending';
  const decide = async (d: 'approve' | 'reject') => {
    if (!a0.id || (d === 'reject' && !note.trim())) return;
    setBusy(true);
    try {
      await decideApproval(a0.id, d, note.trim() || undefined);
      void qc.invalidateQueries({ queryKey: [...qk.all(scope), 'approval'] });
      void qc.invalidateQueries({ queryKey: [...qk.all(scope), 'project'] });
    } catch (err) {
      toast.error(ot('dialog.failed', { why: errorText(err) }));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="oaui-approval" data-approval={a0.id} data-status={status}>
      <div className="oaui-approval-head">
        <span className="oaui-tag">{ot('approval.card')}</span>
        <span>{a0.action}</span>
        <span className="oaui-muted">{a0.requested_by}</span>
      </div>
      {status === 'pending' ? (
        <div className="oaui-approval-ops">
          <input className="oaui-input" value={note} onChange={(ev) => setNote(ev.target.value)} placeholder={ot('dialog.note')} />
          <button className="oaui-btn" disabled={busy} onClick={() => decide('approve')} data-approve>{ot('approval.approve')}</button>
          <button className="oaui-btn ghost" disabled={busy || !note.trim()} onClick={() => decide('reject')} title={ot('dialog.reasonRequired')} data-reject>
            {ot('approval.reject')}
          </button>
        </div>
      ) : <p className="oaui-muted">{ot('approval.done', { status })}</p>}
    </div>
  );
}

function Activity({ item }: { item: Extract<FlowItem, { kind: 'activity' }> }) {
  const last = item.events[item.events.length - 1];
  const text = (((last.payload || {}) as Record<string, unknown>).content as string) || '';
  return (
    <div className="oaui-msg agent" data-activity-row={item.sender}>
    <header className="oaui-msg-head"><Avatar name={item.sender} kind="agent" size={HEAD_AVATAR} /><span className="oaui-msg-name">{item.sender}</span></header>
    <details className="oaui-activity oaui-bubble" data-activity={item.sender}>
      <summary>
        <span>{ot('chat.activity', { count: item.events.length })}</span>
        <span className="oaui-muted oaui-ellipsis">{ot('chat.activityLatest', { text: text.slice(0, 80) })}</span>
      </summary>
      <ol>
        {item.events.map((e) => (
          <li key={e.id}><time className="oaui-mono">{formatStamp(e.timestamp)}</time> {(((e.payload || {}) as Record<string, unknown>).content as string) || ''}</li>
        ))}
      </ol>
    </details>
    </div>
  );
}

/** U14-1: the avatar on the line above the bubble */
const HEAD_AVATAR = 28;

interface Mentions { names: MentionNames; color: (handle: string) => string | undefined; self?: string }

function Message({ e, mine, onThread, showChip, cont = false, mentions, onMenu, reactions, onReact, onJump, flash, threadLink, pinnedHere = false, asTeam }: {
  e: ONMEvent; mine: boolean; onThread?: () => void; showChip: boolean; cont?: boolean; mentions?: Mentions;
  /** U14-3: open the post's menu at a point */
  onMenu?: (x: number, y: number, reactOnly?: boolean) => void; reactions?: Reaction[]; onReact?: (emoji: string, active: boolean) => void;
  onJump?: (id: string, quote?: QuoteRef) => void; flash?: boolean;
  /** U15-3: the thread made from this post, or the thread a 「スレッドを作成」 notice is about */
  threadLink?: { href: string; title: string | null };
  /** U21: the post is pinned in its channel */
  pinnedHere?: boolean;
  /** U19: the representative's reply to a team mention answers as that team */
  asTeam?: string;
}) {
  const p = (e.payload || {}) as Record<string, unknown>;
  const who = senderOf(e);
  if (p.approval && (p.message_type === 'approval')) return <ApprovalCard e={e} />;
  const quote = replyOf(e);
  const qs = quotesOf(e);
  const segs = qs ? splitQuoted((p.content as string) || '', qs) : null;
  const fromButton = (el: HTMLElement) => { const r = el.getBoundingClientRect(); onMenu?.(r.left, r.bottom + 4); };
  const more = onMenu && (
    <>
      {onReact && (
        <button type="button" className="oaui-link oaui-msg-op" aria-label={ot('menu.react')} title={ot('menu.react')} aria-haspopup="menu"
          onClick={(ev) => { const r = ev.currentTarget.getBoundingClientRect(); onMenu(r.left, r.bottom + 4, true); }} data-react-op><SmilePlus size={14} /></button>
      )}
      <button type="button" className="oaui-link oaui-msg-op" aria-label={ot('menu.more')} title={ot('menu.more')} aria-haspopup="menu"
        onClick={(ev) => fromButton(ev.currentTarget)} data-menu-op><MoreHorizontal size={14} /></button>
    </>
  );
  return (
    <article className={`oaui-msg ${who.kind}${mine ? ' mine' : ''}${cont ? ' cont' : ''}${flash ? ' flash' : ''}`} data-event-id={e.id} data-speaker={who.name}
      onContextMenu={(ev) => { if (!onMenu || ev.shiftKey) return; ev.preventDefault(); onMenu(ev.clientX, ev.clientY); }}
      onKeyDown={(ev) => {
        if (!onMenu || !(ev.key === 'ContextMenu' || (ev.key === 'F10' && ev.shiftKey))) return;
        ev.preventDefault();
        fromButton(ev.target as HTMLElement);
      }}>
      {/* U14-1 (Kie): the avatar and name sit above the bubble. U15-1: the time is at the bubble's bottom right, on every post */}
      <header className={cont ? 'oaui-sr' : 'oaui-msg-head'} data-msg-head>
        {!cont && <Avatar name={who.name} kind={who.kind} size={HEAD_AVATAR} />}
        <span className="oaui-msg-name">{mine ? ot('chat.you') : who.name}</span>
        {asTeam && <span className="oaui-chip small" data-as-team={asTeam}>{ot('chat.asTeam', { name: asTeam })}</span>}
        {onThread && !cont && <button className="oaui-link oaui-msg-op" onClick={onThread} data-thread-op><MessageSquareText size={12} /> {ot('chat.thread')}</button>}
        {!cont && more}
      </header>
      <div className="oaui-bubble" data-bubble>
        {cont && (onThread || more) && (
          <span className="oaui-msg-op-float">
            {onThread && <button type="button" className="oaui-link oaui-msg-op" onClick={onThread} aria-label={ot('chat.thread')} title={ot('chat.thread')} data-thread-op><MessageSquareText size={12} /></button>}
            {more}
          </span>
        )}
        {/* U15-2: quotes embedded in the post (Teams-like); an older reply keeps its quote on top */}
        {segs ? segs.map((sg, i) => sg.kind === 'quote'
          ? <QuoteCard key={`q${i}`} quote={sg.quote} onJump={onJump ? () => onJump(sg.quote.message_id, sg.quote) : undefined} />
          : <MessageBody key={`t${i}`} content={sg.text} system={false} mentions={mentions} />) : (
          <>
            {quote && <ReplyCite quote={quote} onJump={onJump ? () => onJump(quote.messageId) : undefined} />}
            <MessageBody content={(p.content as string) || ''} system={e.source.startsWith('system:')} mentions={mentions} />
          </>
        )}
        <PostAttachments items={attachmentsOf(e)} />
        {reactions && <ReactionRow items={reactions} onToggle={onReact} />}
        {threadLink && <ThreadChip href={threadLink.href} title={threadLink.title} />}
        {p.approval ? <ApprovalCard e={e} /> : null}
        <TeamNotes e={e} />
        <div className="oaui-msg-foot">
          {mine && showChip && <DeliveryChip eventId={e.id} />}
          <time className="oaui-mono oaui-msg-time" dateTime={new Date(e.timestamp).toISOString()} data-msg-time>{formatStamp(e.timestamp)}</time>
          {/* U21: by the time, so a follow-on post (its name row hidden) shows it too */}
          {pinnedHere && <span className="oaui-pin-mark" title={ot('pin.mark')} aria-label={ot('pin.mark')} data-pin-mark><Pin size={12} aria-hidden /></span>}
        </div>
      </div>
    </article>
  );
}

/** U19: who a team mention reached, and — with nobody on the role — that the post reached no one (T3). */
function TeamNotes({ e }: { e: ONMEvent }) {
  const m = (e.metadata || {}) as Record<string, unknown>;
  const teams = (Array.isArray(m.oadev_team) ? m.oadev_team : []) as TeamCall[];
  if (!teams.length) return null;
  return (
    <div className="oaui-team-notes">
      {teams.map((t) => t.representative
        ? <p key={t.unit_id} className="oaui-muted oaui-small" data-team-reached={t.handle}>{ot('chat.teamReached', { name: t.name, rep: t.representative.label || t.representative.ref })}</p>
        : <p key={t.unit_id} className="oaui-warn" role="status" data-team-missing={t.handle}>{ot('chat.teamMissing', { handle: t.handle, name: t.name })}</p>)}
    </div>
  );
}

/** U9 B-10: a system notice's operation examples (after 「操作例」) are folded, the lead stays short. */
function MessageBody({ content, system, mentions }: { content: string; system: boolean; mentions?: Mentions }) {
  const { lead, ops } = system ? splitOps(content) : { lead: content, ops: null };
  // U17: an in-app link alone on its line is a card; one inside a sentence is a title chip (the Markdown hooks)
  const linkCtx = useLinkContext();
  const hooks = useLinkHooks();
  const segs = useMemo(() => splitLinkLines(lead, (href) => parseAppLink(href, linkCtx) !== null), [lead, linkCtx]);
  return (
    <div className="oaui-msg-body">
      {segs.map((sg, i) => sg.kind === 'card'
        ? <LinkCard key={`l${i}`} link={parseAppLink(sg.href, linkCtx)!} href={sg.href} label={sg.label} />
        // U14-2: mentions of known agents and people are highlighted in their avatar colour
        : <MarkdownContent key={`t${i}`} content={sg.text} agentNames={mentions?.names.agents ?? []} agentLabels={mentions?.names.agentLabels}
          humanNames={mentions?.names.humans} selfMention={mentions?.self} mentionColor={mentions?.color}
          renderLink={hooks.renderLink} renderImage={hooks.renderImage} />)}
      {ops && (
        <details className="oaui-ops" data-ops>
          <summary>{ot('chat.opsToggle')}</summary>
          <pre className="oaui-mono">{ops}</pre>
        </details>
      )}
    </div>
  );
}

function Preview({ channel, text }: { channel: string; text: string }) {
  const [r, setR] = useState<RoutingPreview | null>(null);
  useEffect(() => {
    let cancelled = false;
    const t = setTimeout(() => {
      routingPreview(channel, text).then((x) => { if (!cancelled) setR(x); }).catch(() => { if (!cancelled) setR(null); });
    }, 350);
    return () => { cancelled = true; clearTimeout(t); };
  }, [channel, text]);
  // the line keeps its place while the first answer is on its way, so the list above does not jump
  if (!r) return <p className="oaui-preview" aria-hidden data-preview-pending>&nbsp;</p>;
  let line: string;
  if (r.targets === null) line = ot('chat.toRouter');
  else if (r.targets.length === 0) line = ot('chat.toNobody');
  else line = `${ot('chat.to')}: ${r.targets.join('、')}（${label('chat.rule', r.rule)}）`;
  return (
    <p className="oaui-preview" data-preview={r.rule}>
      {line}
      {(r.blocked ?? []).length > 0 && <span className="oaui-chip warn">{ot('chat.blocked', { names: (r.blocked ?? []).join('、') })}</span>}
      {(r.needs_approval ?? []).length > 0 && <span className="oaui-chip">{ot('chat.needsApproval', { names: (r.needs_approval ?? []).join('、') })}</span>}
      {(r.offline ?? []).length > 0 && <span className="oaui-chip warn" data-offline>{ot('chat.offline', { names: (r.offline ?? []).join('、') })}</span>}
      {(r.unknown ?? []).length > 0 && <span className="oaui-chip warn" data-unknown>{ot('chat.unknownAgent', { names: (r.unknown ?? []).join('、') })}</span>}
      {(r.teams ?? []).map((t) => t.representative
        ? <span key={t.unit_id} className="oaui-chip" data-preview-team={t.handle}>{ot('chat.teamTo', { name: t.name, rep: t.representative.label || t.representative.ref })}</span>
        : <span key={t.unit_id} className="oaui-chip warn" data-preview-team-missing={t.handle}>{ot('chat.teamNoRep', { handle: t.handle })}</span>)}
    </p>
  );
}

export function Conversation({ channel, projectId }: { channel: string; projectId?: string }) {
  const { ws, scope, me } = useShell();
  const qc = useQueryClient();
  const router = useRouter();
  const params = useSearchParams();
  const conv = useConversation(channel);
  // N1 (Kie): a mention is read once its channel is open on the screen — the blue dot goes away by itself
  const mentionHere = !!useInbox().data?.counts.signals?.channels[channel]?.blue;
  const lastEventId = conv.data?.events?.[conv.data.events.length - 1]?.id;
  useEffect(() => {
    if (!mentionHere || typeof document === 'undefined' || document.hidden) return undefined;
    const t = setTimeout(() => {
      markSignalsRead(channel).then(() => qc.invalidateQueries({ queryKey: [...qk.all(scope), 'inbox'] })).catch(() => { /* next time */ });
    }, 800);
    return () => clearTimeout(t);
  }, [channel, mentionHere, lastEventId, qc, scope]);
  const disc = useDiscover();
  const side = useSidebar(projectId);
  const info = disc.data?.channels.find((c) => c.address === `channel/${channel}`);
  const sideCh = side.data ? sidebarChannels(side.data).find((c) => c.name === channel) : undefined;   // threads are not listed here
  // U9 A-3: never the raw channel-xxxx; a skeleton until the display name is known
  const known = { title: info?.title || sideCh?.title || null, name: channel };
  const title = channelName(known) ?? '';
  const naming = disc.isLoading || (!!projectId && side.isLoading);
  const closed = side.data?.project.status === 'archived';   // U9 A-1: read-only
  // N3 (theme 13): #通知 carries what people must check, 作業連絡 agents' instructions — say so, and ask before talking in #通知
  const role: 'notify' | 'work' | null = sideCh?.notify ? 'notify' : sideCh?.work ? 'work' : null;
  const items = useMemo(() => {
    const all = conv.data?.events ?? [];
    const gone = recalledIds(all);
    return foldActivity(all.filter((e) => !gone.has(e.id) && e.type !== 'workspace.message.recalled'), isShownMessage);
  }, [conv.data]);
  // U11-3: a message continues the one before (same speaker within 5 minutes; an activity fold breaks the run)
  const turns = useMemo(() => groupPosts(items.map((it) => (it.kind === 'message' && !(((it.event.payload || {}) as Record<string, unknown>).message_type === 'approval')
    ? { source: it.event.source, timestamp: it.event.timestamp } : null))), [items]);
  const myRecent = useMemo(() => {
    const mine = (conv.data?.events ?? []).filter((e) => me.email && e.source === `human:${me.email}`);
    return new Set(mine.slice(-5).map((e) => e.id));   // chips for the last few own posts only
  }, [conv.data, me.email]);
  const team = useTeamNames();
  const mentions = useMemo<Mentions>(() => {
    const names: MentionNames = {
      agents: (disc.data?.agents ?? []).map((a) => a.address.replace(/^openagents:/, '')),
      agentLabels: Object.fromEntries((disc.data?.agents ?? []).filter((a) => a.display_name).map((a) => [a.address.replace(/^openagents:/, ''), a.display_name as string])),
      humans: team.data ?? {},
    };
    return { names, color: mentionColorOf(names, me.email ? { email: me.email, name: me.name } : undefined), self: me.email?.toLowerCase() || undefined };
  }, [disc.data, team.data, me.email, me.name]);
  const agents = (disc.data?.agents ?? []).filter((a) => (info?.participants ?? []).some((p) => p.replace(/^openagents:/, '') === a.address.replace(/^openagents:/, '')));
  const model = agents.length === 1 ? agents[0].model || ot('chat.unknown') : ot('chat.unknown');

  const scroller = useRef<HTMLDivElement>(null);
  const atBottom = useRef(true);
  // U24: the post the reader's eye is on stays put while posts are added above it or dropped (not the scroll height)
  const anchor = useRef<{ id: string; offset: number } | null>(null);
  const headNow = isAtHead(conv.data);
  useLayoutEffect(() => {
    const el = scroller.current;
    if (!el) return;
    if (anchor.current) {
      restoreAnchor(el, anchor.current);
      anchor.current = null;
    } else if (atBottom.current && headNow) {
      el.scrollTop = el.scrollHeight;
    }
  }, [items.length, conv.data?.events[0]?.id, headNow]);
  useEffect(() => { atBottom.current = true; }, [channel]);

  const loadOlder = async () => {
    if (scroller.current) anchor.current = anchorOf(scroller.current);
    await conv.loadOlder();
  };
  const loadNewer = async () => {
    if (scroller.current) anchor.current = anchorOf(scroller.current);
    await conv.loadNewer();
  };
  // U24: read on before the reader reaches an end — about 1.5 screens ahead, older at the top, newer at the bottom
  const topEdge = useRef<HTMLDivElement>(null);
  const bottomEdge = useRef<HTMLDivElement>(null);
  const loaders = useRef({ older: loadOlder, newer: loadNewer });
  loaders.current = { older: loadOlder, newer: loadNewer };
  const edgeState = useRef({ hasMore: false, head: true, loading: false });
  edgeState.current = { hasMore: !!conv.data?.hasMore, head: headNow, loading: conv.loadingOlder || conv.loadingNewer };
  useEffect(() => {
    const root = scroller.current;
    if (!root || typeof IntersectionObserver === 'undefined') return;
    const ahead = Math.round(root.clientHeight * 1.5);
    const io = new IntersectionObserver((entries) => {
      for (const en of entries) {
        if (!en.isIntersecting || edgeState.current.loading) continue;
        if (en.target === topEdge.current && edgeState.current.hasMore) void loaders.current.older();
        if (en.target === bottomEdge.current && !edgeState.current.head) void loaders.current.newer();
      }
    }, { root, rootMargin: `${ahead}px 0px ${ahead}px 0px` });
    if (topEdge.current) io.observe(topEdge.current);
    if (bottomEdge.current) io.observe(bottomEdge.current);
    return () => io.disconnect();
  }, [channel, conv.isSuccess, conv.loadingOlder, conv.loadingNewer, headNow]);
  const backToHead = async () => {
    atBottom.current = true;
    await conv.backToHead();
  };

  // U15-3: a post that already has a thread opens it; otherwise the title dialog first
  const threadOfRoot = useMemo(() => new Map((sideCh?.threads ?? []).filter((t) => t.root_event_id).map((t) => [t.root_event_id as string, t] as const)), [sideCh]);
  const [threadFor, setThreadFor] = useState<ONMEvent | null>(null);
  const openThread = async (e: ONMEvent) => {
    if (!sideCh || !projectId) return;
    const existing = threadOfRoot.get(e.id);
    if (existing) { router.push(paths.channel(ws, existing.name, projectId)); return; }
    setThreadFor(e);
  };
  const makeThread = async (e: ONMEvent, title: string) => {
    if (!sideCh || !projectId) return;
    try {
      const r = await createThread(sideCh.id, e.id, title || undefined);
      setThreadFor(null);
      await Promise.all([qc.invalidateQueries({ queryKey: qk.sidebar(scope, projectId) }), qc.invalidateQueries({ queryKey: qk.discover(scope) })]);   // U9 A-3
      router.push(paths.channel(ws, r.thread.name, projectId));
    } catch (err) {
      toast.error(ot('dialog.failed', { why: errorText(err) }));
    }
  };
  /** U15-3: the way into the thread made from this post, or the one a 「スレッドを作成」 notice announces */
  const threadLinkOf = (e: ONMEvent): { href: string; title: string | null } | undefined => {
    const t = threadOfRoot.get(e.id);
    if (t) return { href: paths.channel(ws, t.name, projectId), title: t.title };
    const o = ((e.metadata || {}) as Record<string, unknown>).oadev as { kind?: string; thread?: { name?: string; title?: string | null } } | undefined;
    if (o?.kind === 'thread.created' && o.thread?.name) return { href: paths.channel(ws, o.thread.name, projectId), title: o.thread.title ?? null };
    return undefined;
  };

  // ---- U14-3: the post's menu, replies, reactions, recall, links to a post
  const [menu, setMenu] = useState<{ e: ONMEvent; x: number; y: number; reactOnly?: boolean } | null>(null);
  const closeMenu = useCallback(() => setMenu(null), []);
  // U15-2: replies are quotes embedded in the composer — lead text, then each quote with what is written after it
  const [quotes, setQuotes] = useState<{ id: string; quote: QuoteRef; after: string }[]>([]);
  const composer = useRef<HTMLTextAreaElement>(null);
  const composeBox = useRef<HTMLDivElement>(null);
  useEffect(() => { setQuotes([]); setMenu(null); }, [channel]);
  const removeQuote = (id: string) => {
    const i = quotes.findIndex((x) => x.id === id);
    if (i < 0) return;
    const carried = quotes[i].after.trim();   // what was written after it joins the text before it
    if (carried && i === 0) setText((t) => (t.trim() ? `${t.trimEnd()}\n${carried}` : carried));
    setQuotes((qs) => qs.filter((x) => x.id !== id).map((x) => (carried && i > 0 && x.id === quotes[i - 1].id
      ? { ...x, after: x.after.trim() ? `${x.after.trimEnd()}\n${carried}` : carried } : x)));
  };
  const reactable = useMemo(() => items.flatMap((it) => (it.kind === 'message' && canReact(it.event) ? [it.event.id] : [])).slice(-200), [items]);
  const reactKey = [...qk.messages(scope, channel), 'reactions', reactable.join(',')];
  const reacts = useQuery({ queryKey: reactKey, queryFn: () => getReactions(reactable), enabled: reactable.length > 0, refetchInterval: 15_000 });
  const toggleReaction = async (id: string, emoji: string, active: boolean) => {
    try {
      const now = await setReaction(id, emoji, active);
      qc.setQueryData<Record<string, Reaction[]>>(reactKey, (old) => ({ ...(old ?? {}), [id]: now }));
    } catch (err) { toast.error(ot('dialog.failed', { why: errorText(err) })); }
  };
  const convPath = projectId ? paths.channel(ws, channel, projectId) : paths.channel(ws, channel);
  const flashId = params.get('msg');
  const [flash, setFlash] = useState<string | null>(null);
  const jumpTo = useCallback((id: string) => {
    const el = scroller.current?.querySelector<HTMLElement>(`[data-event-id="${CSS.escape(id)}"]`);
    if (!el) return false;
    el.scrollIntoView({ block: 'center' });
    atBottom.current = false;
    setFlash(id);
    setTimeout(() => setFlash((f) => (f === id ? null : f)), 2400);
    return true;
  }, []);
  /** U15-9: a quote of this conversation scrolls to the post; one from elsewhere opens it there */
  const openQuote = (id: string, quote?: QuoteRef) => {
    if (quote?.channel && quote.channel !== channel) {
      router.push(`${quote.project ? paths.channel(ws, quote.channel, quote.project) : paths.channel(ws, quote.channel)}?msg=${encodeURIComponent(id)}`);
      return;
    }
    void jumpInto(id);
  };
  // U24: a post outside the window — read the piece around it, then land on it
  const [jumpPending, setJumpPending] = useState<string | null>(null);
  const jumpInto = useCallback(async (id: string) => {
    if (jumpTo(id)) return;
    try {
      if (await conv.loadAround(id)) setJumpPending(id);
      else toast.error(ot('chat.postNotFound'));
    } catch (err) { toast.error(ot('dialog.failed', { why: errorText(err) })); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jumpTo, channel]);
  useEffect(() => {
    if (jumpPending && jumpTo(jumpPending)) setJumpPending(null);
  }, [jumpPending, items, jumpTo]);
  const flashed = useRef<string | null>(null);
  useEffect(() => {   // a link to a post (?msg=): scroll to it — read the piece around it when it is not loaded
    if (!flashId || flashed.current === flashId || !conv.isSuccess) return;
    flashed.current = flashId;
    void jumpInto(flashId);
  }, [flashId, conv.isSuccess, jumpInto]);
  const copy = async (value: string, done: string) => {
    try { await copyText(value); toast.success(done); }   // U15-8: works over plain http too
    catch (err) { toast.error(ot('dialog.failed', { why: errorText(err) })); }
  };
  // ---- U21: the channel's pinned posts (shared). Until the server keeps pins (404), nothing is offered.
  const pinKey = [...qk.messages(scope, channel), 'pins'];
  const pins = useQuery({ queryKey: pinKey, queryFn: () => listPins(channel), retry: false, staleTime: 30_000,
    refetchInterval: (q) => (q.state.status === 'error' ? false : 60_000) });   // a server without pins (404) is not asked again
  const pinned = useMemo(() => pinnedIds(pins.data?.pins), [pins.data]);
  const asTeam = useMemo(() => repliesAsTeam(conv.data?.events ?? []), [conv.data]);
  const [pinsOpen, setPinsOpen] = useState(false);
  useEffect(() => setPinsOpen(false), [channel]);
  const togglePin = async (e: ONMEvent, on: boolean) => {
    if (on && !canPinMore(pins.data?.pins)) { toast.error(ot('pin.full', { limit: pins.data?.limit ?? PIN_LIMIT })); return; }
    const before = pins.data;
    qc.setQueryData<{ pins: PinRow[]; limit: number }>(pinKey, (old) => ({ limit: old?.limit ?? PIN_LIMIT, pins: applyPin(old?.pins, e, on, me.email || '') }));
    try {
      const now = await setPin(channel, e.id, on);
      qc.setQueryData(pinKey, now);
      toast.success(ot(on ? 'pin.done' : 'pin.undone'));
    } catch (err) {
      qc.setQueryData(pinKey, before);
      toast.error(ot('dialog.failed', { why: errorText(err) }));
    }
  };
  /** a pin of a post not loaded here: open the conversation at it (the ?msg= link loads and flashes it) */
  const openPin = (id: string) => { setPinsOpen(false); void jumpInto(id); };
  const actionsFor = (e: ONMEvent): MenuActions => {
    const who = senderOf(e);
    const content = (((e.payload || {}) as Record<string, unknown>).content as string) || '';
    return {
      react: canReact(e) ? (emoji) => { const mine = (reacts.data?.[e.id] ?? []).some((r) => r.emoji === emoji && r.mine); void toggleReaction(e.id, emoji, !mine); } : undefined,
      reply: closed || who.kind === 'system' ? undefined : () => {
        const id = `${e.id}-${Date.now()}`;
        const agent = who.kind === 'agent' ? e.source.replace(/^openagents:/, '') : null;
        setQuotes((qs) => [...qs, { id, quote: quoteOf(e, who.name, { channel, project: projectId ?? null }), after: replyPrefix('', agent) }]);   // replying to an agent names it, so it wakes
        setTimeout(() => {   // the caret after the prefilled @name, so what is typed follows it
          const box = composeBox.current?.querySelector<HTMLTextAreaElement>(`[data-compose-after="${CSS.escape(id)}"]`);
          if (box) { box.focus(); box.setSelectionRange(box.value.length, box.value.length); box.scrollIntoView({ block: 'nearest' }); }
        }, 0);
      },
      thread: sideCh && projectId ? () => void openThread(e) : undefined,
      copyText: () => void copy(content, ot('menu.copied')),
      copyLink: () => void copy(messageLink(window.location.origin, convPath, e.id), ot('menu.linkCopied')),
      pin: pins.isSuccess && !closed && !pinned.has(e.id) && senderOf(e).kind !== 'system' ? () => void togglePin(e, true) : undefined,
      unpin: pins.isSuccess && !closed && pinned.has(e.id) ? () => void togglePin(e, false) : undefined,
      recall: canRecall(e, me.email) ? () => {
        if (!window.confirm(ot('menu.recallConfirm'))) return;
        void recallPost(e.id).then(() => {
          qc.setQueryData<Conv>(qk.messages(scope, channel), (old) => old ? { ...old, events: old.events.filter((x) => x.id !== e.id) } : old);
          setQuotes((qs) => qs.filter((x) => x.quote.message_id !== e.id));
          toast.success(ot('menu.recalled'));
        }).catch((err) => toast.error(ot('dialog.failed', { why: errorText(err) })));
      } : undefined,
    };
  };

  const [text, setText] = useState('');
  const [sending, setSending] = useState(false);
  // U15-3: in a thread, its root post comes first; the thread's first message names the root's author
  const parentCh = side.data ? sidebarChannels(side.data).find((c) => c.threads.some((t) => t.name === channel)) : undefined;
  const threadId = parentCh?.threads.find((t) => t.name === channel)?.id;
  const rootQ = useQuery({ queryKey: [...qk.messages(scope, channel), 'thread-root', threadId ?? ''], queryFn: () => getThreadRoot(threadId as string), enabled: !!threadId, staleTime: 60_000 });
  const prefilled = useRef<string | null>(null);
  useEffect(() => {
    const handle = authorHandle(rootQ.data?.root);
    if (!threadId || !handle || !conv.isSuccess || prefilled.current === channel) return;
    prefilled.current = channel;
    if (items.length === 0) setText((t) => (t.trim() ? t : `@${handle} `));
  }, [threadId, rootQ.data, conv.isSuccess, items.length, channel]);
  const [failed, setFailed] = useState(false);
  // U12-2: files to send with the next post (attach button, drop on the composer, paste an image)
  const [files, setFiles] = useState<PendingFile[]>([]);
  const fileInput = useRef<HTMLInputElement>(null);
  const addFiles = (list: FileList | File[] | null) => {
    const more = Array.from(list || []).filter((f) => f.size > 0);
    if (more.length) setFiles((cur) => [...cur, ...more.map((file, i) => ({ id: `${Date.now()}-${i}-${file.name}`, file, progress: null }))]);
  };
  const composed = composeContent(text, quotes);
  const submit = async () => {
    const content = composed.trim();
    if ((!content && !files.length) || sending) return;
    if (role === 'notify' && !window.confirm(ot('chat.notifyConfirm'))) return;
    setSending(true);
    setFailed(false);
    try {
      const uploaded = await Promise.all(files.map((f) => uploadAttachment(f.file, channel,
        (fr) => setFiles((cur) => cur.map((x) => (x.id === f.id ? { ...x, progress: fr } : x))))));
      const body = content || uploaded.map((a) => attachmentName(a.filename)).join(', ');
      const ev = quotes.length ? await sendComposed(channel, body, me, uploaded, quotes.map((x) => x.quote)) : await send(channel, body, me, uploaded);
      setFiles([]);
      setText('');
      setQuotes([]);
      atBottom.current = true;
      qc.setQueryData<Conv>(qk.messages(scope, channel), (old) => old ? { ...old, events: mergeEvents(old.events, [ev]) } : old);
    } catch {
      setFailed(true);
    } finally {
      setSending(false);
    }
  };
  const pasteFiles = (ev: React.ClipboardEvent) => { const imgs = Array.from(ev.clipboardData.files || []); if (imgs.length) { ev.preventDefault(); addFiles(imgs); return true; } return false; };
  // U15-9/10: a pasted link to a post becomes a quote of it, like Teams; Ctrl+Shift+V pastes the link as text
  // (a paste event does not say how it was asked for, so the shortcut is remembered for a moment)
  const plainPaste = useRef(0);
  const noteKey = (ev: React.KeyboardEvent) => { if ((ev.ctrlKey || ev.metaKey) && ev.shiftKey && ev.key.toLowerCase() === 'v') plainPaste.current = Date.now(); };
  const findPost = async (link: { channel: string; messageId: string }): Promise<ONMEvent | null> => {
    const here = link.channel === channel ? (conv.data?.events ?? []).find((x) => x.id === link.messageId) : undefined;
    if (here) return here;
    try { return (await loadHistory(link.channel)).events.find((x) => x.id === link.messageId) ?? null; } catch { return null; }
  };
  const insertAt = (box: HTMLTextAreaElement, text: string, set: (v: string) => void) => {
    const a = box.selectionStart ?? box.value.length, b = box.selectionEnd ?? a;
    set(box.value.slice(0, a) + text + box.value.slice(b));
  };
  const onPaste = (after: string | null) => (ev: React.ClipboardEvent<HTMLTextAreaElement>) => {
    if (pasteFiles(ev)) return;
    if (Date.now() - plainPaste.current < 1500) { plainPaste.current = 0; return; }   // Ctrl+Shift+V: as text
    const text = ev.clipboardData.getData('text/plain');
    const link = parseMessageLink(text, window.location.origin, ws);
    if (!link) return;
    ev.preventDefault();
    const box = ev.currentTarget;
    const setBox = (v: string) => (after === null ? setText(v) : setQuotes((qs) => qs.map((x) => (x.id === after ? { ...x, after: v } : x))));
    void findPost(link).then((post) => {
      if (!post) { insertAt(box, text, setBox); toast.error(ot('compose.linkNotFound')); return; }
      const who = senderOf(post);
      const id = `${post.id}-${Date.now()}`;
      const q = { id, quote: quoteOf(post, who.name, { channel: link.channel, project: link.projectId }), after: '' };
      setQuotes((qs) => {   // the quote goes where the link was pasted: after the lead text, or after that quote's text
        const i = after === null ? -1 : qs.findIndex((x) => x.id === after);
        const out = [...qs];
        out.splice(i + 1, 0, q);
        return out;
      });
      setTimeout(() => composeBox.current?.querySelector<HTMLTextAreaElement>(`[data-compose-after="${CSS.escape(id)}"]`)?.focus(), 0);
    });
  };
  // ---- U22: typing @ offers who to address (this channel's agents, the project's members, then the workspace)
  const projectMembers = useProjectDetail(projectId).data?.members;
  const orgQ = useOrg(projectId);
  const mentionCands = useMemo<MentionCandidate[]>(() => {
    const out: MentionCandidate[] = [];
    // U19: the project's roles first-class with this channel's agents (the handle reaches the representative only)
    for (const u of orgQ.data?.units ?? []) {
      out.push({ handle: u.handle, label: u.name, kind: 'team', group: 1, online: true,
        note: u.representative ? ot('mention.teamRep', { name: u.representative.label || u.representative.ref }) : ot('mention.teamNoRep') });
    }
    const online = (status?: string | null) => status === 'online' || status === 'active';
    const allAgents = disc.data?.agents ?? [];
    const nameOf = (handle: string) => allAgents.find((a) => a.address.replace(/^openagents:/, '') === handle);
    if (projectId) {
      // Kie (U22 rework): in a project, only its roles and its members — no agents from outside the project
      for (const m of projectMembers ?? []) {
        if (m.kind === 'agent') out.push({ handle: m.ref, label: nameOf(m.ref)?.display_name || m.ref, kind: 'agent', group: 1, online: online(nameOf(m.ref)?.status) });
        else out.push({ handle: m.ref, label: m.display_name || team.data?.[m.ref.toLowerCase()] || m.ref, kind: 'human', group: 1 });
      }
      return out.filter((c) => c.handle !== me.email);
    }
    for (const a of agents) {
      const h = a.address.replace(/^openagents:/, '');
      out.push({ handle: h, label: a.display_name || h, kind: 'agent', group: 0, online: online(a.status) });
    }
    for (const m of projectMembers ?? []) {
      if (m.kind === 'agent') out.push({ handle: m.ref, label: nameOf(m.ref)?.display_name || m.ref, kind: 'agent', group: 1, online: online(nameOf(m.ref)?.status) });
      else out.push({ handle: m.ref, label: m.display_name || team.data?.[m.ref.toLowerCase()] || m.ref, kind: 'human', group: 1 });
    }
    for (const a of allAgents) {
      const h = a.address.replace(/^openagents:/, '');
      out.push({ handle: h, label: a.display_name || h, kind: 'agent', group: 2, online: online(a.status) });
    }
    for (const [email, name] of Object.entries(team.data ?? {})) out.push({ handle: email, label: name, kind: 'human', group: 2 });
    return out.filter((c) => c.handle !== me.email);   // not oneself
  }, [agents, projectId, projectMembers, disc.data, team.data, me.email, orgQ.data]);
  // Kie (U22 rework 4): what counts as a mention while typing — the candidates, a person's e-mail local part, @agents / @all
  const hlHandles = useMemo(() => {
    const hs = new Set<string>(['agents', 'all']);
    for (const c of mentionCands) {
      hs.add(c.handle);
      if (c.kind === 'human' && c.handle.includes('@')) hs.add(c.handle.split('@')[0]);
    }
    return [...hs];
  }, [mentionCands]);
  const [men, setMen] = useState<{ box: string; at: { start: number; query: string }; index: number } | null>(null);
  const menItems = useMemo(() => (men ? bySection(rankMentions(mentionCands, men.at.query)) : []), [men, mentionCands]);
  const boxValue = (box: string) => (box === 'lead' ? text : quotes.find((x) => x.id === box)?.after ?? '');
  const setBoxValue = (box: string, v: string) => (box === 'lead' ? setText(v) : setQuotes((qs) => qs.map((x) => (x.id === box ? { ...x, after: v } : x))));
  const boxEl = (box: string) => composeBox.current?.querySelector<HTMLTextAreaElement>(box === 'lead' ? '[data-compose-lead]' : `[data-compose-after="${CSS.escape(box)}"]`);
  /** after typing or moving the caret: is the caret in an @word? */
  const trackMention = (box: string, el: HTMLTextAreaElement) => {
    const at = mentionAt(el.value, el.selectionStart ?? el.value.length);
    setMen((cur) => (at ? { box, at, index: cur && cur.box === box && cur.at.start === at.start ? cur.index : 0 } : null));
  };
  const pickMention = (c: MentionCandidate) => {
    if (!men) return;
    const r = applyMention(boxValue(men.box), men.at, c.handle);
    const box = men.box;
    setBoxValue(box, r.text);
    setMen(null);
    setTimeout(() => { const el = boxEl(box); if (el) { el.focus(); el.setSelectionRange(r.caret, r.caret); } }, 0);
  };
  /** the picker's keys, before the composer's own (Enter would send otherwise) */
  const mentionKey = (box: string, ev: React.KeyboardEvent) => {
    if (!men || men.box !== box || !menItems.length || ev.nativeEvent.isComposing || ev.keyCode === 229) return false;
    if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
      ev.preventDefault();
      const n = menItems.length;
      setMen({ ...men, index: (men.index + (ev.key === 'ArrowDown' ? 1 : n - 1)) % n });
      return true;
    }
    if (ev.key === 'Enter' || ev.key === 'Tab') { ev.preventDefault(); pickMention(menItems[Math.min(men.index, menItems.length - 1)]); return true; }
    if (ev.key === 'Escape') { ev.preventDefault(); setMen(null); return true; }
    return false;
  };
  const mentionProps = (box: string) => ({
    onKeyUp: (ev: React.KeyboardEvent<HTMLTextAreaElement>) => { if (!['ArrowDown', 'ArrowUp', 'Enter', 'Tab', 'Escape'].includes(ev.key)) trackMention(box, ev.currentTarget); },
    onClick: (ev: React.MouseEvent<HTMLTextAreaElement>) => trackMention(box, ev.currentTarget),
    onBlur: () => setMen((cur) => (cur && cur.box === box ? null : cur)),
    'aria-expanded': !!men && men.box === box && menItems.length > 0,
    'aria-autocomplete': 'list' as const,
  });
  /** Enter sends from any box of the composer (never while an IME is composing); Esc in an empty quote box takes the quote out */
  const sendKey = (ev: React.KeyboardEvent, onEscape?: () => void) => {
    if (ev.key === 'Enter' && !ev.shiftKey && !ev.nativeEvent.isComposing && ev.keyCode !== 229) { ev.preventDefault(); void submit(); }
    if (ev.key === 'Escape' && onEscape) { ev.preventDefault(); onEscape(); }
  };
  const newTaskHref = `?${new URLSearchParams({ ...Object.fromEntries(params), new: 'task' })}`;

  return (
    <div className="oaui-conv">
      <div className="oaui-center-head">
        <span className="oaui-hash">#</span><span className="oaui-ellipsis" data-conv-title><ChannelName ch={known} loading={naming} /></span>
        {projectId && !closed && <Link className="oaui-btn oaui-head-btn" href={newTaskHref} scroll={false} data-new-task><Plus size={14} />{ot('chat.newTask')}</Link>}
      </div>
      {closed && projectId && <ClosedBanner pid={projectId} />}
      {(pins.data?.pins.length ?? 0) > 0 && (
        <PinsBar rows={pins.data!.pins} open={pinsOpen} onToggle={() => setPinsOpen((o) => !o)} onOpen={openPin}
          nameOf={(e) => (e ? senderOf(e).name : '')} whoOf={(handle) => mentions?.names.humans?.[handle] ?? handle} />
      )}
      {role && (
        <div className="oaui-chan-role" data-channel-role={role}>
          <p className="oaui-muted oaui-small">{ot(role === 'notify' ? 'chat.notifyRole' : 'chat.workRole')}</p>
          {role === 'notify' && projectId && <NotifySettings projectId={projectId} />}
        </div>
      )}
      <div className="oaui-conv-scroll" ref={scroller} role="log" aria-live="polite" aria-relevant="additions" aria-label={ot('chat.log')}
        onScroll={(ev) => { const el = ev.currentTarget; atBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40; }}>
        <div ref={topEdge} className="oaui-edge" aria-hidden data-edge="top" />
        {conv.data?.hasMore && <button className="oaui-link oaui-older" onClick={loadOlder} disabled={conv.loadingOlder} data-load-older>
          {conv.loadingOlder ? ot('chat.loading') : ot('chat.loadOlder')}</button>}
        {conv.isSuccess && conv.data && !conv.data.hasMore && items.length > 0 && <p className="oaui-muted oaui-chan-start" data-channel-start>{ot('chat.channelStart')}</p>}
        {conv.isError && <p className="oaui-muted">{ot('chat.loadFailed')}</p>}
        {conv.isSuccess && items.length === 0 && !threadId && <p className="oaui-muted">{role ? ot(role === 'notify' ? 'chat.notifyRole' : 'chat.workRole') : ot('chat.empty')}</p>}
        {conv.isLoading && <div className="oaui-skeleton" aria-busy="true" />}
        {threadId && (
          <div className="oaui-thread-root" data-thread-root>
            <p className="oaui-cat">{ot('thread.root')}{rootQ.data?.parent && projectId && (
              <Link className="oaui-link" href={paths.channel(ws, rootQ.data.parent.name, projectId)}> · {ot('thread.rootIn', { name: rootQ.data.parent.title || rootQ.data.parent.name })}</Link>)}</p>
            {rootQ.data?.root ? (
              <Message e={rootQ.data.root} mine={!!me.email && rootQ.data.root.source === `human:${me.email}`} showChip={false} mentions={mentions} />
            ) : rootQ.isSuccess ? <p className="oaui-muted">{ot('thread.rootGone')}</p> : null}
          </div>
        )}
        {items.map((it, i) => it.kind === 'activity'
          ? <Activity key={it.key} item={it} />
          : <Message key={it.event.id} e={it.event} mine={!!me.email && it.event.source === `human:${me.email}`} cont={turns[i]}
              showChip={myRecent.has(it.event.id)} mentions={mentions} onThread={sideCh && projectId ? () => openThread(it.event) : undefined}
              onMenu={(x, y, reactOnly) => setMenu({ e: it.event, x, y, reactOnly })} reactions={reacts.data?.[it.event.id]} flash={flash === it.event.id}
              onReact={canReact(it.event) && !closed ? (emoji, active) => void toggleReaction(it.event.id, emoji, active) : undefined}
              onJump={(id, quote) => openQuote(id, quote)} threadLink={threadLinkOf(it.event)} pinnedHere={pinned.has(it.event.id)} asTeam={asTeam.get(it.event.id)} />)}
        {!headNow && conv.loadingNewer && <p className="oaui-muted oaui-older">{ot('chat.loading')}</p>}
        <div ref={bottomEdge} className="oaui-edge" aria-hidden data-edge="bottom" />
      </div>
      {!headNow && (
        <button type="button" className="oaui-btn oaui-to-head" onClick={() => void backToHead()} data-to-head>
          {(conv.data?.pendingNew ?? 0) > 0 ? ot('chat.toHeadNew', { count: conv.data?.pendingNew ?? 0 }) : ot('chat.toHead')}
        </button>
      )}
      {threadFor && <ThreadDialog root={threadFor} onCreate={(title) => makeThread(threadFor, title)} onClose={() => setThreadFor(null)} />}
      {menu && <MessageMenu x={menu.x} y={menu.y} actions={actionsFor(menu.e)} onClose={closeMenu} reactOnly={menu.reactOnly}
        mineReactions={new Set((reacts.data?.[menu.e.id] ?? []).filter((r) => r.mine).map((r) => r.emoji))} />}
      {closed ? <p className="oaui-composer oaui-muted" data-read-only>{ot('chat.readOnly')}</p> : (
      <form className="oaui-composer" onSubmit={(ev) => { ev.preventDefault(); void submit(); }}
        onDragOver={(ev) => { if (ev.dataTransfer.types.includes('Files')) { ev.preventDefault(); ev.currentTarget.classList.add('drop'); } }}
        onDragLeave={(ev) => ev.currentTarget.classList.remove('drop')}
        onDrop={(ev) => { if (ev.dataTransfer.files.length) { ev.preventDefault(); ev.currentTarget.classList.remove('drop'); addFiles(ev.dataTransfer.files); } }}>
        {men && <MentionPicker items={menItems} index={Math.min(men.index, Math.max(0, menItems.length - 1))} onPick={pickMention} />}
        <Preview channel={channel} text={composed} />
        <p className="oaui-meta oaui-mono">{ot('chat.meta', { model, effort: ot('chat.unknown'), mode: ot('chat.unknown') })}</p>
        <PendingFiles files={files} busy={sending} onRemove={(id) => setFiles((cur) => cur.filter((f) => f.id !== id))} />
        <div className="oaui-composer-row">
          <input ref={fileInput} type="file" multiple hidden onChange={(ev) => { addFiles(ev.target.files); ev.target.value = ''; }} data-attach-input />
          <button type="button" className="oaui-icon oaui-attach-btn" onClick={() => fileInput.current?.click()} disabled={sending}
            aria-label={ot('attach.add')} title={ot('attach.add')} data-attach><Paperclip size={18} /></button>
          <div className={`oaui-compose-stack${quotes.length ? ' has-quotes' : ''}`} ref={composeBox} data-compose>
            <MentionTextarea ref={composer} value={text} handles={hlHandles} data-compose-lead
              onPaste={onPaste(null)} rows={quotes.length ? 1 : 2} placeholder={role === 'notify' ? ot('chat.notifyPlaceholder') : ot('chat.placeholder', { name: title ? `#${title}` : ot('chat.thisChannel') })}
              onChange={(ev) => { setText(ev.target.value); trackMention('lead', ev.target); }} {...mentionProps('lead')}
              onKeyDown={(ev) => { if (mentionKey('lead', ev)) return; noteKey(ev); sendKey(ev); }} />
            {quotes.map((q) => (
              <div key={q.id} className="oaui-compose-quote" data-compose-quote={q.quote.message_id}>
                <QuoteCard quote={q.quote} onJump={() => openQuote(q.quote.message_id, q.quote)} onRemove={() => removeQuote(q.id)} />
                <MentionTextarea value={q.after} handles={hlHandles} rows={2} placeholder={ot('compose.after')} data-compose-after={q.id} onPaste={onPaste(q.id)}
                  onChange={(ev) => { const v = ev.target.value; setQuotes((qs) => qs.map((x) => (x.id === q.id ? { ...x, after: v } : x))); trackMention(q.id, ev.target); }}
                  {...mentionProps(q.id)}
                  onKeyDown={(ev) => { if (mentionKey(q.id, ev)) return; noteKey(ev); sendKey(ev, () => { if (!q.after.trim()) removeQuote(q.id); }); }} />
              </div>
            ))}
          </div>
          <button type="submit" className="oaui-btn" disabled={sending || (!composed.trim() && !files.length)}>{sending ? ot('chat.sending') : ot('chat.send')}</button>
        </div>
        {failed && <p className="oaui-error" role="alert">{ot('chat.sendFailed')}</p>}
      </form>
      )}
    </div>
  );
}
