import { describe, expect, it } from 'vitest';
import { avatarOf } from './u11';
import { canReact, canRecall, mentionColorOf, messageLink, replyOf, replyPrefix } from './u14';

describe('U14-2 mention colours', () => {
  const color = mentionColorOf({ agents: ['OAdev-gemini'], agentLabels: {}, humans: { 'kie@oadev.local': 'Kie' } });
  it('uses the avatar colour of the one mentioned', () => {
    expect(color('OAdev-gemini')).toBe(avatarOf('OAdev-gemini', 'agent').color);
    expect(color('kie@oadev.local')).toBe(avatarOf('Kie', 'human').color);   // a person: the colour of their name, as on their posts
    expect(color('KIE@oadev.local')).toBe(avatarOf('Kie', 'human').color);
  });
  it('colours oneself even before the roster has loaded, and any e-mail handle (U15)', () => {
    const early = mentionColorOf({ agents: [], agentLabels: {}, humans: {} }, { email: 'kie@oadev.local', name: 'Kie' });
    expect(early('kie@oadev.local')).toBe(avatarOf('Kie', 'human').color);
    expect(early('someone@x.test')).toBe(avatarOf('someone@x.test', 'human').color);
  });
  it('leaves @all and unknown handles to the neutral look', () => {
    expect(color('all')).toBeUndefined();
    expect(color('nobody')).toBeUndefined();
  });
});


describe('U14-3 the post menu rules', () => {
  const mine = { id: 'e1', source: 'human:kie@x', payload: { content: 'hi' }, metadata: { target_agents: ['__no_response__'] } };
  it('lets one recall only own posts that woke nobody, as the server does', () => {
    expect(canRecall(mine, 'kie@x')).toBe(true);
    expect(canRecall(mine, 'other@x')).toBe(false);
    expect(canRecall({ ...mine, metadata: { target_agents: ['gemini'] } }, 'kie@x')).toBe(false);
    expect(canRecall({ ...mine, metadata: { target_agents: ['__no_response__'], approval_id: 'a' } }, 'kie@x')).toBe(false);
    expect(canRecall({ ...mine, metadata: { target_agents: ['__no_response__'], routing_choice: { status: 'assigned' } } }, 'kie@x')).toBe(false);
    expect(canRecall({ ...mine, id: 'optimistic-1' }, 'kie@x')).toBe(false);
  });
  it('takes reactions on people\'s chat posts only', () => {
    expect(canReact(mine)).toBe(true);
    expect(canReact({ ...mine, source: 'openagents:gemini' })).toBe(true);   // U15-5: agents' posts too
    expect(canReact({ ...mine, source: 'system:projects' })).toBe(false);
    expect(canReact({ ...mine, payload: { message_type: 'status' } })).toBe(false);
  });
  it('reads the server\'s quote on a reply', () => {
    expect(replyOf(mine)).toBeNull();
    expect(replyOf({ ...mine, metadata: { reply_to: { message_id: 'm0', sender_name: 'Gemini', content: '元の文', recalled: false } } }))
      .toEqual({ messageId: 'm0', sender: 'Gemini', content: '元の文', recalled: false });
    expect(replyOf({ ...mine, metadata: { reply_to: { message_id: 'm0', sender_address: 'openagents:gemini', content: '', recalled: true } } })?.sender).toBe('gemini');
  });
  it('names the agent replied to, once', () => {
    expect(replyPrefix('見ました', 'OAdev-gemini')).toBe('@OAdev-gemini 見ました');
    expect(replyPrefix('@OAdev-gemini 見ました', 'OAdev-gemini')).toBe('@OAdev-gemini 見ました');
    expect(replyPrefix('見ました', null)).toBe('見ました');
  });
  it('links to one post in the new UI', () => {
    expect(messageLink('https://x.test', '/w/ws/p/p1/c/general', 'ev 1')).toBe('https://x.test/w/ws/p/p1/c/general?msg=ev+1');
  });
});
