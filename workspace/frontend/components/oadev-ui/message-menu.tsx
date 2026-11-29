'use client';

/**
 * U14-3 (Kie 2026-11-29): a post's context menu, as in Teams / Chatwork / LINE / Discord. Right-click a post, or
 * its 「…」 button (keyboard and touch), or the context-menu key / Shift+F10 inside it.
 *
 *   reactions (people's chat posts) · 返信 · スレッドを作成 · 文面をコピー · リンクをコピー · 送信を取り消す (own, allowed)
 *
 * Every action is an upstream API (reply_to, threads, reactions, recall). Editing a post is not offered (bit/Kie:
 * an edit would not reach agents again; recall and post again instead).
 */
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { Copy, Link2, MessageSquareText, Pin, PinOff, Reply, Undo2, X } from 'lucide-react';
import { ot } from '@/lib/oadev-ui/i18n';
import { REACTIONS, type Reaction, type ReplyQuote } from '@/lib/oadev-ui/u14';

export interface MenuActions {
  react?: (emoji: string) => void;
  reply?: () => void;
  thread?: () => void;
  copyText: () => void;
  copyLink: () => void;
  /** U21: pin the post to the channel / take it off (only where the server keeps pins) */
  pin?: () => void;
  unpin?: () => void;
  recall?: () => void;
}

/** The menu at a point (right-click) or under a button; arrow keys move, Esc and outside clicks close. */
export function MessageMenu({ x, y, actions, mineReactions, onClose, reactOnly = false }: {
  x: number; y: number; actions: MenuActions; mineReactions: Set<string>; onClose: () => void;
  /** U15-5: the 😊 button opens the emoji choice alone */
  reactOnly?: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState({ left: x, top: y });
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    setPos({ left: Math.max(8, Math.min(x, window.innerWidth - r.width - 8)), top: Math.max(8, Math.min(y, window.innerHeight - r.height - 8)) });
    (el.querySelector('[role="menuitem"]') as HTMLElement | null)?.focus();
  }, [x, y]);
  useEffect(() => {
    const away = (ev: MouseEvent) => { if (ref.current && !ref.current.contains(ev.target as Node)) onClose(); };
    const esc = (ev: KeyboardEvent) => { if (ev.key === 'Escape') { ev.preventDefault(); onClose(); } };
    const gone = () => onClose();
    document.addEventListener('mousedown', away);
    document.addEventListener('keydown', esc);
    window.addEventListener('resize', gone);
    // the person scrolling closes it; a scroll the layout makes (a line appearing below the list) does not
    document.addEventListener('wheel', gone, { capture: true, passive: true });
    document.addEventListener('touchmove', gone, { capture: true, passive: true });
    return () => {
      document.removeEventListener('mousedown', away);
      document.removeEventListener('keydown', esc);
      window.removeEventListener('resize', gone);
      document.removeEventListener('wheel', gone, true);
      document.removeEventListener('touchmove', gone, true);
    };
  }, [onClose]);
  const run = (fn?: () => void) => () => { onClose(); fn?.(); };
  const move = (ev: React.KeyboardEvent) => {
    const items = Array.from(ref.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? []);
    const i = items.indexOf(document.activeElement as HTMLElement);
    const go = (n: number) => { ev.preventDefault(); items[(n + items.length) % items.length]?.focus(); };
    if (ev.key === 'ArrowDown') go(i + 1);
    else if (ev.key === 'ArrowUp') go(i - 1);
    else if (ev.key === 'ArrowRight' && (items[i]?.dataset.react)) go(i + 1);
    else if (ev.key === 'ArrowLeft' && (items[i]?.dataset.react)) go(i - 1);
    else if (ev.key === 'Home') go(0);
    else if (ev.key === 'End') go(items.length - 1);
    else if (ev.key === 'Tab') { ev.preventDefault(); onClose(); }
  };
  const Item = ({ icon, label, act, danger, name }: { icon: ReactNode; label: string; act?: () => void; danger?: boolean; name: string }) => act ? (
    <button type="button" role="menuitem" tabIndex={-1} className={`oaui-menu-item${danger ? ' danger' : ''}`} onClick={run(act)} data-menu-item={name}>
      {icon}<span>{label}</span>
    </button>
  ) : null;
  return (
    <div ref={ref} className="oaui-menu" role="menu" aria-label={ot('menu.label')} style={{ left: pos.left, top: pos.top }} onKeyDown={move}
      onContextMenu={(ev) => ev.preventDefault()} data-message-menu>
      {actions.react && (
        <div className="oaui-menu-reacts" role="group" aria-label={ot('menu.react')}>
          {REACTIONS.map((emo) => (
            <button key={emo} type="button" role="menuitem" tabIndex={-1} className={`oaui-menu-react${mineReactions.has(emo) ? ' on' : ''}`}
              aria-pressed={mineReactions.has(emo)} aria-label={emo} onClick={run(() => actions.react!(emo))} data-react={emo}>{emo}</button>
          ))}
        </div>
      )}
      {!reactOnly && <>
      <Item name="reply" icon={<Reply size={14} />} label={ot('menu.reply')} act={actions.reply} />
      <Item name="thread" icon={<MessageSquareText size={14} />} label={ot('menu.thread')} act={actions.thread} />
      <Item name="copy-text" icon={<Copy size={14} />} label={ot('menu.copyText')} act={actions.copyText} />
      <Item name="copy-link" icon={<Link2 size={14} />} label={ot('menu.copyLink')} act={actions.copyLink} />
      <Item name="pin" icon={<Pin size={14} />} label={ot('menu.pin')} act={actions.pin} />
      <Item name="unpin" icon={<PinOff size={14} />} label={ot('menu.unpin')} act={actions.unpin} />
      {actions.recall && <div className="oaui-menu-sep" role="separator" />}
      <Item name="recall" icon={<Undo2 size={14} />} label={ot('menu.recall')} act={actions.recall} danger />
      </>}
    </div>
  );
}

/** The reactions under a post; pressing one toggles one's own (people's chat posts only). */
export function ReactionRow({ items, onToggle }: { items: Reaction[]; onToggle?: (emoji: string, active: boolean) => void }) {
  const shown = items.filter((r) => r.count > 0);
  if (!shown.length) return null;
  return (
    <div className="oaui-reactions" data-reactions>
      {shown.map((r) => (
        <button key={r.emoji} type="button" className={`oaui-reaction${r.mine ? ' mine' : ''}`} aria-pressed={r.mine} disabled={!onToggle}
          title={ot(r.mine ? 'react.mine' : 'react.other')} onClick={() => onToggle?.(r.emoji, !r.mine)} data-reaction={r.emoji}>
          <span aria-hidden>{r.emoji}</span><span className="oaui-mono">{r.count}</span>
        </button>
      ))}
    </div>
  );
}

/** The quoted post above a reply's body (and above the composer while replying). */
export function ReplyCite({ quote, onJump, onCancel }: { quote: ReplyQuote; onJump?: () => void; onCancel?: () => void }) {
  const text = quote.recalled ? ot('reply.recalled') : quote.content.replace(/\s+/g, ' ').slice(0, 140);
  return (
    <div className="oaui-reply-cite" data-reply-cite={quote.messageId}>
      <Reply size={12} aria-hidden />
      {onJump ? (
        <button type="button" className="oaui-reply-body" onClick={onJump} title={ot('reply.jump')} data-reply-jump>
          <span className="oaui-reply-to">{ot('reply.to', { name: quote.sender })}</span><span className={quote.recalled ? 'oaui-muted' : undefined}>{text}</span>
        </button>
      ) : (
        <span className="oaui-reply-body"><span className="oaui-reply-to">{ot('reply.to', { name: quote.sender })}</span><span>{text}</span></span>
      )}
      {onCancel && <button type="button" className="oaui-icon" onClick={onCancel} aria-label={ot('reply.cancel')} title={ot('reply.cancel')} data-reply-cancel><X size={14} /></button>}
    </div>
  );
}
