import { describe, expect, it } from 'vitest';
import { applyMention, mentionAt, rankMentions, type MentionCandidate } from './u22';

describe('U22 mention suggestions', () => {
  it('finds the @word under the caret, not an e-mail', () => {
    expect(mentionAt('hello @OA', 9)).toEqual({ start: 6, query: 'OA' });
    expect(mentionAt('@', 1)).toEqual({ start: 0, query: '' });
    expect(mentionAt('確認して、@調', 7)).toEqual({ start: 5, query: '調' });
    expect(mentionAt('kie@example.com', 15)).toBeNull();
    expect(mentionAt('hello @OA done', 14)).toBeNull();   // the caret is past the word
  });
  it('ranks this channel first, then the project, then the rest; names match too', () => {
    const c: MentionCandidate[] = [
      { handle: 'OAdev-gemini', label: 'OAdev-gemini', kind: 'agent', group: 2 },
      { handle: 'OAdev-claude-opus', label: 'OAdev-claude-opus', kind: 'agent', group: 0, online: true },
      { handle: 'kie@x.dev', label: 'Kie', kind: 'human', group: 1 },
      { handle: 'agent-x', label: '小明', kind: 'agent', group: 2 },
    ];
    expect(rankMentions(c, '').map((x) => x.handle)).toEqual(['OAdev-claude-opus', 'kie@x.dev', 'OAdev-gemini', 'agent-x']);
    expect(rankMentions(c, 'oadev').map((x) => x.handle)).toEqual(['OAdev-claude-opus', 'OAdev-gemini']);
    expect(rankMentions(c, '小').map((x) => x.handle)).toEqual(['agent-x']);
    expect(rankMentions(c, 'gem').map((x) => x.handle)).toEqual(['OAdev-gemini']);
    expect(rankMentions(c, 'zzz')).toEqual([]);
  });
  it('inserts the handle with a space and puts the caret after it', () => {
    expect(applyMention('hello @OA', { start: 6, query: 'OA' }, 'OAdev-gemini')).toEqual({ text: 'hello @OAdev-gemini ', caret: 20 });
    expect(applyMention('@ki please', { start: 0, query: 'ki' }, 'kie@x.dev')).toEqual({ text: '@kie@x.dev please', caret: 11 });
  });
});
