import { describe, expect, it } from 'vitest';
import { applyMention, bySection, MENTION_MAX, mentionAt, mentionSpans, rankMentions, type MentionCandidate } from './u22';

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
  it('shows at most four, narrowed by what is typed, teams before individuals', () => {
    const c: MentionCandidate[] = [
      { handle: '調査', label: '調査', kind: 'team', group: 1 },
      { handle: '設計', label: '設計', kind: 'team', group: 1 },
      { handle: 'a@x', label: 'Aoi', kind: 'human', group: 1 },
      { handle: 'agent-b', label: 'agent-b', kind: 'agent', group: 1 },
      { handle: 'agent-c', label: 'agent-c', kind: 'agent', group: 1 },
      { handle: 'agent-d', label: 'agent-d', kind: 'agent', group: 1 },
    ];
    expect(MENTION_MAX).toBe(4);
    expect(rankMentions(c, '')).toHaveLength(4);
    expect(rankMentions(c, 'agent').map((x) => x.handle)).toEqual(['agent-b', 'agent-c', 'agent-d']);
    expect(rankMentions(c, '調').map((x) => x.handle)).toEqual(['調査']);
    const shown = bySection([c[2], c[0], c[3], c[1]]);
    expect(shown.map((x) => x.handle)).toEqual(['調査', '設計', 'a@x', 'agent-b']);
  });
  it('finds the mentions being typed, as the delivery reads them', () => {
    const hs = ['OAdev-gemini', 'OAdev-gemini-2', '調査', 'kie@x.dev', 'agents'];
    const t = '@調査お願い、@OAdev-gemini と @OAdev-gemini-2 と kie@x.dev と @kie@x.dev @OAdev-geminix @agents';
    const got = mentionSpans(t, hs).map((s) => t.slice(s.start, s.end));
    expect(got).toEqual(['@調査', '@OAdev-gemini', '@OAdev-gemini-2', '@kie@x.dev', '@agents']);
    expect(mentionSpans('no mention here', hs)).toEqual([]);
    expect(mentionSpans('@調査', [])).toEqual([]);
  });
});
