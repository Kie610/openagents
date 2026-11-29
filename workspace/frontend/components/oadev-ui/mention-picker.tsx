'use client';

/**
 * U22: the list of who to address, shown above the composer while an @word is typed. The keys stay in the
 * textarea (↑↓ to move, Enter / Tab to choose, Esc to close); a row is chosen with mousedown so the caret stays.
 * Kie (U22 rework): teams (U19 roles) and individuals sit under their own headings; at most four rows.
 */
import { Fragment } from 'react';
import { Bot, User, Users } from 'lucide-react';
import { ot } from '@/lib/oadev-ui/i18n';
import type { MentionCandidate } from '@/lib/oadev-ui/u22';

const sectionOf = (c: MentionCandidate) => (c.kind === 'team' ? 'team' : 'person');

export function MentionPicker({ items, index, onPick }: { items: MentionCandidate[]; index: number; onPick: (c: MentionCandidate) => void }) {
  if (!items.length) return null;
  return (
    <ul className="oaui-mention-picker" role="listbox" aria-label={ot('mention.title')} data-mention-picker>
      {items.map((c, i) => (
        <Fragment key={`${c.kind}:${c.handle}`}>
          {(i === 0 || sectionOf(items[i - 1]) !== sectionOf(c)) && (
            <li role="presentation" className="oaui-mention-section" data-mention-section={sectionOf(c)}>
              {ot(sectionOf(c) === 'team' ? 'mention.sectionTeam' : 'mention.sectionPerson')}
            </li>
          )}
          <li role="option" aria-selected={i === index} className={i === index ? 'on' : ''} data-mention-option={c.handle} data-mention-kind={c.kind}
            onMouseDown={(ev) => { ev.preventDefault(); onPick(c); }}>
            {c.kind === 'agent' ? <Bot size={14} aria-hidden /> : c.kind === 'team' ? <Users size={14} aria-hidden /> : <User size={14} aria-hidden />}
            <span className="oaui-ellipsis oaui-mention-label">{c.label}</span>
            {c.label !== c.handle && <span className="oaui-ellipsis oaui-muted oaui-mention-handle">@{c.handle}</span>}
            {c.note && <span className="oaui-ellipsis oaui-muted oaui-mention-note" data-mention-note>{c.note}</span>}
            {c.kind !== 'team' && c.group !== 1 && (
              <span className="oaui-muted oaui-mention-where">{ot(c.group === 0 ? 'mention.inChannel' : 'mention.inWorkspace')}</span>
            )}
            {c.kind === 'agent' && <span className={`oaui-dot${c.online ? ' on' : ''}`} aria-label={ot(c.online ? 'mention.online' : 'mention.offline')} />}
          </li>
        </Fragment>
      ))}
    </ul>
  );
}
