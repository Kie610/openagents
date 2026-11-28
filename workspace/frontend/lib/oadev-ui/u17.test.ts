import { describe, expect, it } from 'vitest';
import { excerpt, parseAppLink, splitLinkLines } from './u17';

const O = 'http://app.test';
const WS = 'ws1';
const FILE = '0f8fad5b-d9cb-469f-a165-70867728950e';
const ctx = { origin: O, ws: WS, fileId: (h: string) => (h.includes(`/v1/files/${FILE}`) ? FILE : undefined) };

describe('U17 parseAppLink', () => {
  it('reads the kinds of this app', () => {
    expect(parseAppLink(`${O}/w/${WS}/p/P1/docs/D1`, ctx)).toEqual({ kind: 'doc', projectId: 'P1', doc: 'D1' });
    expect(parseAppLink(`${O}/w/${WS}/knowledge/K1`, ctx)).toEqual({ kind: 'knowledge', id: 'K1' });
    expect(parseAppLink(`${O}/w/${WS}/p/P1/tasks/T1`, ctx)).toEqual({ kind: 'task', projectId: 'P1', taskId: 'T1' });
    expect(parseAppLink(`${O}/w/${WS}/p/P1`, ctx)).toEqual({ kind: 'project', projectId: 'P1' });
    expect(parseAppLink(`${O}/w/${WS}/p/P1/c/ch-1`, ctx)).toEqual({ kind: 'channel', projectId: 'P1', channel: 'ch-1' });
    expect(parseAppLink(`${O}/w/${WS}/p/P1/c/ch-1?msg=E1`, ctx)?.kind).toBe('message');
    expect(parseAppLink(`${O}/v1/files/${FILE}`, ctx)).toEqual({ kind: 'image', fileId: FILE });
    expect(parseAppLink(`/w/${WS}/p/P1/docs/D1`, ctx)?.kind).toBe('doc');   // a relative link of this app
  });
  it('leaves outside links, other workspaces and pages with nothing to show as links', () => {
    expect(parseAppLink('https://example.com/w/ws1/p/P1/docs/D1', ctx)).toBeNull();
    expect(parseAppLink(`${O}/w/other/p/P1/docs/D1`, ctx)).toBeNull();
    expect(parseAppLink(`${O}/w/${WS}/inbox`, ctx)).toBeNull();
    expect(parseAppLink('https://example.com/x.png', ctx)).toBeNull();   // an outside image is never read as ours
    expect(parseAppLink(undefined, ctx)).toBeNull();
    expect(parseAppLink('mailto:a@b.c', ctx)).toBeNull();
  });
});

describe('U17 splitLinkLines', () => {
  const isApp = (h: string) => parseAppLink(h, ctx) !== null;
  const doc = `${O}/w/${WS}/p/P1/docs/D1`;
  it('a link alone on its line becomes a card; the text around it stays', () => {
    const s = splitLinkLines(`見てください\n${doc}\nどうですか`, isApp);
    expect(s).toEqual([{ kind: 'text', text: '見てください' }, { kind: 'card', href: doc, label: null }, { kind: 'text', text: 'どうですか' }]);
    expect(splitLinkLines(`  [設計メモ](${doc})  `, isApp)).toEqual([{ kind: 'card', href: doc, label: '設計メモ' }]);
    expect(splitLinkLines(`<${doc}>`, isApp)).toEqual([{ kind: 'card', href: doc, label: null }]);
  });
  it('a link inside a sentence, an outside link and a code block stay text', () => {
    const inline = `この ${doc} を見て`;
    expect(splitLinkLines(inline, isApp)).toEqual([{ kind: 'text', text: inline }]);
    expect(splitLinkLines('https://example.com/a', isApp)).toEqual([{ kind: 'text', text: 'https://example.com/a' }]);
    const code = `\`\`\`\n${doc}\n\`\`\``;
    expect(splitLinkLines(code, isApp)).toEqual([{ kind: 'text', text: code }]);
    expect(splitLinkLines(`![図](${O}/v1/files/${FILE})`, isApp)).toEqual([{ kind: 'text', text: `![図](${O}/v1/files/${FILE})` }]);
  });
});

describe('U17 excerpt', () => {
  it('drops Markdown marks and cuts long text', () => {
    expect(excerpt('# 題\n\n**太字** と [リンク](http://x) と `code`')).toBe('題 太字 と リンク と code');
    expect(excerpt('あ'.repeat(200), 10)).toBe(`${'あ'.repeat(10)}…`);
  });
});
