import { describe, expect, it } from 'vitest';
import { authorHandle, titleFrom } from './u15';

describe('U15-3 threads', () => {
  it("titles a thread from the post's first line, 60 characters at most", () => {
    expect(titleFrom('> 引用\n\n本文の一行目\n二行目')).toBe('引用');
    expect(titleFrom('# 見出し')).toBe('見出し');
    expect(titleFrom('あ'.repeat(80))).toHaveLength(60);
    expect(titleFrom('')).toBe('');
  });
  it("names the root post's author in the thread's first message", () => {
    expect(authorHandle({ source: 'openagents:OAdev-gemini' })).toBe('OAdev-gemini');
    expect(authorHandle({ source: 'human:kie@oadev.local' })).toBe('kie@oadev.local');
    expect(authorHandle({ source: 'system:projects' })).toBeNull();
    expect(authorHandle(null)).toBeNull();
  });
});
