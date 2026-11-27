'use client';

/**
 * A conversation: the same events the legacy UI shows (chat messages; agents'
 * intermediate steps are left out in U0b), newest at the bottom, older pages on
 * demand, and a composer. Enter sends, Shift+Enter breaks the line, and Enter
 * while an IME is composing never sends.
 */
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { MarkdownContent } from '@/components/chat/markdown-content';
import { isShownMessage, send } from '@/lib/oadev-ui/client';
import { formatStamp } from '@/lib/oadev-ui/format';
import { ot } from '@/lib/oadev-ui/i18n';
import { qk } from '@/lib/oadev-ui/keys';
import { mergeEvents, recalledIds, type Conversation as Conv } from '@/lib/oadev-ui/messages';
import type { ONMEvent } from '@/lib/types';
import { useShell } from './shell-context';
import { useConversation, useDiscover } from './queries';

function senderOf(e: ONMEvent): { name: string; human: boolean } {
  const p = (e.payload || {}) as Record<string, unknown>;
  const human = e.source.startsWith('human:');
  return { name: (p.sender_name as string) || e.source.replace(/^(openagents:|human:|system:)/, ''), human };
}

function Message({ e, mine }: { e: ONMEvent; mine: boolean }) {
  const p = (e.payload || {}) as Record<string, unknown>;
  const who = senderOf(e);
  const approval = !!p.approval;
  return (
    <article className={`oaui-msg${who.human ? ' human' : ' agent'}`} data-event-id={e.id}>
      <header>
        <span className="oaui-msg-name">{mine ? ot('chat.you') : who.name}</span>
        <time className="oaui-mono">{formatStamp(e.timestamp)}</time>
        {approval && <span className="oaui-tag">{ot('chat.approval')}</span>}
      </header>
      <div className="oaui-msg-body"><MarkdownContent content={(p.content as string) || ''} agentNames={[]} /></div>
    </article>
  );
}

export function Conversation({ channel }: { channel: string }) {
  const { scope, me } = useShell();
  const qc = useQueryClient();
  const conv = useConversation(channel);
  const disc = useDiscover();
  const title = disc.data?.channels.find((c) => c.address === `channel/${channel}`)?.title || channel;
  const events = useMemo(() => {
    const all = conv.data?.events ?? [];
    const gone = recalledIds(all);
    return all.filter((e) => isShownMessage(e) && !gone.has(e.id));
  }, [conv.data]);

  // stay at the bottom when new messages arrive, unless the reader scrolled up
  const scroller = useRef<HTMLDivElement>(null);
  const atBottom = useRef(true);
  const prevHeight = useRef(0);
  const olderPending = useRef(false);
  useLayoutEffect(() => {
    const el = scroller.current;
    if (!el) return;
    if (olderPending.current) {
      el.scrollTop += el.scrollHeight - prevHeight.current;   // keep the reader's place after loading older
      olderPending.current = false;
    } else if (atBottom.current) {
      el.scrollTop = el.scrollHeight;
    }
    prevHeight.current = el.scrollHeight;
  }, [events.length]);
  useEffect(() => { atBottom.current = true; }, [channel]);

  const loadOlder = async () => {
    const el = scroller.current;
    prevHeight.current = el?.scrollHeight ?? 0;
    olderPending.current = true;
    await conv.loadOlder();
  };

  const [text, setText] = useState('');
  const [sending, setSending] = useState(false);
  const [failed, setFailed] = useState(false);
  const submit = async () => {
    const content = text.trim();
    if (!content || sending) return;
    setSending(true);
    setFailed(false);
    try {
      const ev = await send(channel, content, me);
      setText('');
      atBottom.current = true;
      qc.setQueryData<Conv>(qk.messages(scope, channel), (old) => old ? { ...old, events: mergeEvents(old.events, [ev]) } : old);
    } catch {
      setFailed(true);   // the text stays in the box
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="oaui-conv">
      <div className="oaui-center-head"><span className="oaui-hash">#</span><span className="oaui-ellipsis">{title}</span></div>
      <div
        className="oaui-conv-scroll"
        ref={scroller}
        onScroll={(ev) => {
          const el = ev.currentTarget;
          atBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
        }}
      >
        {conv.data?.hasMore && (
          <button className="oaui-link oaui-older" onClick={loadOlder} disabled={conv.loadingOlder}>{ot('chat.loadOlder')}</button>
        )}
        {conv.isError && <p className="oaui-muted">{ot('chat.loadFailed')}</p>}
        {conv.isSuccess && events.length === 0 && <p className="oaui-muted">{ot('chat.empty')}</p>}
        {conv.isLoading && <div className="oaui-skeleton" aria-busy="true" />}
        {events.map((e) => <Message key={e.id} e={e} mine={!!me.email && e.source === `human:${me.email}`} />)}
      </div>
      <form className="oaui-composer" onSubmit={(ev) => { ev.preventDefault(); void submit(); }}>
        <textarea
          value={text}
          rows={2}
          placeholder={ot('chat.placeholder', { name: `#${title}` })}
          onChange={(ev) => setText(ev.target.value)}
          onKeyDown={(ev) => {
            if (ev.key === 'Enter' && !ev.shiftKey && !ev.nativeEvent.isComposing && ev.keyCode !== 229) {
              ev.preventDefault();
              void submit();
            }
          }}
        />
        <button type="submit" className="oaui-btn" disabled={sending || !text.trim()}>{sending ? ot('chat.sending') : ot('chat.send')}</button>
        {failed && <p className="oaui-error" role="alert">{ot('chat.sendFailed')}</p>}
      </form>
    </div>
  );
}
