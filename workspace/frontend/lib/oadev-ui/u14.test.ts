import { describe, expect, it } from 'vitest';
import { avatarOf } from './u11';
import { mentionColorOf } from './u14';

describe('U14-2 mention colours', () => {
  const color = mentionColorOf({ agents: ['OAdev-gemini'], agentLabels: {}, humans: { 'kie@oadev.local': 'Kie' } });
  it('uses the avatar colour of the one mentioned', () => {
    expect(color('OAdev-gemini')).toBe(avatarOf('OAdev-gemini', 'agent').color);
    expect(color('kie@oadev.local')).toBe(avatarOf('Kie', 'human').color);   // a person: the colour of their name, as on their posts
    expect(color('KIE@oadev.local')).toBe(avatarOf('Kie', 'human').color);
  });
  it('leaves @all and unknown handles to the neutral look', () => {
    expect(color('all')).toBeUndefined();
    expect(color('nobody')).toBeUndefined();
  });
});
