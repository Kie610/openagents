import { describe, expect, it } from 'vitest';
import { authorHandle, composeContent, parseMessageLink, quoteBlock, quoteOf, quotesOf, splitQuoted, titleFrom } from './u15';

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


describe('U15-2 replies with embedded quotes', () => {
  const a = quoteOf({ id: 'm1', source: 'openagents:gemini', timestamp: 1, payload: { content: '一行目\n二行目' } }, 'Gemini');
  const b = quoteOf({ id: 'm2', source: 'human:kie@x', timestamp: 2, payload: { content: '別の話' } }, 'Kie');
  it('writes quotes as Markdown blockquotes, alternating with the text', () => {
    expect(quoteBlock(a)).toBe('> **Gemini**:\n> 一行目\n> 二行目');
    const c = composeContent('', [{ quote: a, after: '了解です' }, { quote: b, after: 'こちらも' }]);
    expect(c).toBe('> **Gemini**:\n> 一行目\n> 二行目\n\n了解です\n\n> **Kie**:\n> 別の話\n\nこちらも');
    expect(composeContent('はじめに', [{ quote: a, after: '' }])).toBe('はじめに\n\n> **Gemini**:\n> 一行目\n> 二行目');
  });
  it('reads a post back into text and quote cards in order', () => {
    const c = composeContent('前置き', [{ quote: a, after: '了解です' }, { quote: b, after: 'こちらも' }]);
    expect(splitQuoted(c, [a, b])).toEqual([
      { kind: 'text', text: '前置き' }, { kind: 'quote', quote: a }, { kind: 'text', text: '了解です' },
      { kind: 'quote', quote: b }, { kind: 'text', text: 'こちらも' },
    ]);
    expect(splitQuoted('quote not here', [a])).toBeNull();
    expect(splitQuoted('x', [])).toBeNull();
  });
  it('cuts a long quote and keeps only well-formed quotes from a payload', () => {
    expect(quoteOf({ id: 'x', source: 's', timestamp: 0, payload: { content: 'あ'.repeat(600) } }, 'S').excerpt).toHaveLength(501);
    expect(quotesOf({ payload: { quotes: [a, { bad: 1 }] } })).toEqual([a]);
    expect(quotesOf({ payload: {} })).toBeNull();
  });
});

describe('U15-9 message links', () => {
  const o = 'http://192.168.1.254:3000';
  it('reads back a link to a post of this workspace', () => {
    expect(parseMessageLink(`${o}/w/ws1/p/p1/c/channel-ab?msg=e1`, o, 'ws1')).toEqual({ ws: 'ws1', projectId: 'p1', channel: 'channel-ab', messageId: 'e1' });
    expect(parseMessageLink(`  ${o}/w/ws1/c/channel-x?msg=e2  `, o, 'ws1')).toEqual({ ws: 'ws1', projectId: null, channel: 'channel-x', messageId: 'e2' });
  });
  it('leaves other text alone', () => {
    expect(parseMessageLink(`${o}/w/ws1/p/p1/c/channel-ab`, o, 'ws1')).toBeNull();          // no ?msg
    expect(parseMessageLink(`https://example.com/w/ws1/c/x?msg=e`, o, 'ws1')).toBeNull();   // another site
    expect(parseMessageLink(`${o}/w/other/c/x?msg=e`, o, 'ws1')).toBeNull();               // another workspace
    expect(parseMessageLink(`see ${o}/w/ws1/c/x?msg=e`, o, 'ws1')).toBeNull();             // a sentence with a link
    expect(parseMessageLink('hello', o, 'ws1')).toBeNull();
  });
});
