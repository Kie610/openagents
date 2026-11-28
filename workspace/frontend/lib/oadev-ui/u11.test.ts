import { describe, expect, it } from 'vitest';
import { AVATAR_COLORS, avatarOf, groupPosts, initials } from './u11';

const lum = (h: string) => {
  const c = [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
};
const ratio = (a: string, b: string) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };

describe('U11-4 speaker avatars', () => {
  it('initials: two words, e-mail local part, a shared agent prefix dropped, CJK first character', () => {
    expect(initials('Acceptance Admin')).toBe('AA');
    expect(initials('kie@example.com')).toBe('K');
    expect(initials('OAdev-claude-opus')).toBe('CO');
    expect(initials('OAdev-codex-62sol')).toBe('C6');
    expect(initials('OAdev-gemini')).toBe('OG');
    expect(initials('bit')).toBe('B');
    expect(initials('ビット')).toBe('ビ');
    expect(initials('')).toBe('?');
  });
  it('the colour is stable per name, from a fixed set where white initials pass AA (≥ 4.5:1)', () => {
    expect(avatarOf('bit', 'agent').color).toBe(avatarOf('BIT', 'agent').color);
    expect(AVATAR_COLORS).toContain(avatarOf('Acceptance Admin', 'human').color);
    for (const c of AVATAR_COLORS) expect(ratio('#ffffff', c)).toBeGreaterThanOrEqual(5);
    expect(avatarOf('system:projects', 'system').text).toBe('');
  });
});

describe('U11-3 speaker turns', () => {
  it('a post continues the one before when it is the same sender within 5 minutes', () => {
    const at = (m: number) => new Date(Date.UTC(2026, 10, 28, 9, m)).toISOString();
    expect(groupPosts([
      { source: 'human:a', timestamp: at(0) }, { source: 'human:a', timestamp: at(4) },   // continues
      { source: 'human:a', timestamp: at(12) },                                             // too late: a new turn
      { source: 'openagents:x', timestamp: at(12) },                                       // another speaker
      null, { source: 'openagents:x', timestamp: at(13) },                                 // something between: a new turn
    ])).toEqual([false, true, false, false, false, false]);
  });
});
