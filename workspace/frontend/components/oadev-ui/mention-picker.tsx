'use client';

/**
 * U22: the list of who to address, shown above the composer while an @word is typed. The keys stay in the
 * textarea (↑↓ to move, Enter / Tab to choose, Esc to close); a row is chosen with mousedown so the caret stays.
 */
import { Bot, User, Users } from 'lucide-react';
import { ot } from '@/lib/oadev-ui/i18n';
import type { MentionCandidate } from '@/lib/oadev-ui/u22';

export function MentionPicker({ items, index, onPick }: { items: MentionCandidate[]; index: number; onPick: (c: MentionCandidate) => void }) {
  if (!items.length) return null;
  return (
    <ul className="oaui-mention-picker" role="listbox" aria-label={ot('mention.title')} data-mention-picker>
      {items.map((c, i) => (
        <li key={c.handle} role="option" aria-selected={i === index} className={i === index ? 'on' : ''} data-mention-option={c.handle}
          onMouseDown={(ev) => { ev.preventDefault(); onPick(c); }}>
          {c.kind === 'agent' ? <Bot size={14} aria-hidden /> : c.kind === 'team' ? <Users size={14} aria-hidden /> : <User size={14} aria-hidden />}
          <span className="oaui-ellipsis oaui-mention-label">{c.label}</span>
          {c.label !== c.handle && <span className="oaui-ellipsis oaui-muted oaui-mention-handle">@{c.handle}</span>}
          {c.note && <span className="oaui-ellipsis oaui-muted oaui-mention-note" data-mention-note>{c.note}</span>}
          <span className="oaui-muted oaui-mention-where">{c.kind === 'team' ? ot('mention.team') : ot(c.group === 0 ? 'mention.inChannel' : c.group === 1 ? 'mention.inProject' : 'mention.inWorkspace')}</span>
          {c.kind === 'agent' && <span className={`oaui-dot${c.online ? ' on' : ''}`} aria-label={ot(c.online ? 'mention.online' : 'mention.offline')} />}
        </li>
      ))}
    </ul>
  );
}
