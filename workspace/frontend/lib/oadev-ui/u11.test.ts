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

import { projectIcon, railLabel } from './u11';

describe('U11-5 project icon and rail label', () => {
  it('the icon is the chosen emoji and colour, else initials on a colour from the name', () => {
    expect(projectIcon('OpenAgents 改造開発', { emoji: '🛠', color: '#2d7d46' })).toEqual({ emoji: '🛠', text: '', color: '#2d7d46' });
    const d = projectIcon('OpenAgents 改造開発', null);
    expect(d.emoji).toBeNull();
    expect(d.text).toBe('O改');
    expect(d.color).toBe(projectIcon('OpenAgents 改造開発').color);
  });
  it('the rail label is the own label, else the name (cut to fit by the rail)', () => {
    expect(railLabel('OpenAgents 改造開発', 'OA改造')).toBe('OA改造');
    expect(railLabel('OpenAgents 改造開発', '  ')).toBe('OpenAgents 改造開発');
    expect(railLabel('試作3検証')).toBe('試作3検証');
  });
});

import { createFolder, deleteFolder, moveIntoFolder, railEntries, renameFolder, takeOutOfFolder, toggleFolder, EMPTY_FOLDERS } from './u11';

describe('U11-6 project folders', () => {
  const shown = ['a', 'b', 'c', 'd'];
  const view = (f: Parameters<typeof railEntries>[1]) => railEntries(shown, f).map((e) => (e.kind === 'folder' ? `[${e.folder.name}:${e.projects.join('')}]` : e.id)).join(' ');
  it('with nothing saved the rail is the project list', () => {
    expect(view(EMPTY_FOLDERS)).toBe('a b c d');
  });
  it('create (at the project\'s place), put in, rename, fold, take out, ungroup', () => {
    let f = createFolder(shown, EMPTY_FOLDERS, ' UI 系 ', 'b', 'f1');
    expect(view(f)).toBe('a [UI 系:b] c d');
    f = moveIntoFolder(shown, f, 'd', 'f1');
    expect(view(f)).toBe('a [UI 系:bd] c');
    f = renameFolder(f, 'f1', 'UI');
    f = toggleFolder(f, 'f1');
    expect(f.folders[0].collapsed).toBe(true);
    f = takeOutOfFolder(shown, f, 'b');
    expect(view(f)).toBe('a [UI:d] b c');                 // right after the folder
    f = createFolder(shown, f, 'other', 'c', 'f2');
    f = moveIntoFolder(shown, f, 'd', 'f2');               // a project is in one folder at most
    expect(view(f)).toBe('a [UI:] b [other:cd]');
    f = deleteFolder(shown, f, 'f2');
    expect(view(f)).toBe('a [UI:] b c d');                 // its projects take its place
  });
  it('a closed project is skipped, a new project goes to the end, a folder the order lost still shows', () => {
    const f = { folders: [{ id: 'f1', name: 'X', collapsed: false, projects: ['b', 'gone'] }], order: ['p:c'] };
    expect(railEntries(['a', 'b', 'c', 'e'], f).map((e) => (e.kind === 'folder' ? `[${e.projects.join('')}]` : e.id))).toEqual(['c', '[b]', 'a', 'e']);
  });
});

import { attachmentsOf } from './client';

describe('U12-2 attachments in a post', () => {
  it('reads payload.attachments in either spelling and skips entries without a file', () => {
    const e = (payload: Record<string, unknown>) => ({ id: 'e', type: 'workspace.message.posted', source: 'human:a', target: 'channel/x', payload, metadata: {}, timestamp: 0, visibility: 'channel' });
    expect(attachmentsOf(e({ attachments: [{ fileId: 'f1', filename: 'a.png', contentType: 'image/png', url: 'u' },
      { file_id: 'f2', filename: 'b.txt', content_type: 'text/plain' }, { filename: 'no-id' }] }))).toEqual([
      { fileId: 'f1', filename: 'a.png', contentType: 'image/png', url: 'u' },
      { fileId: 'f2', filename: 'b.txt', contentType: 'text/plain', url: '' },
    ]);
    expect(attachmentsOf(e({ content: 'x' }))).toEqual([]);
  });
});

import { attachmentName } from './client';
describe('U12-2 attachment names', () => {
  it('shows the file name, not the storage path or its stamp', () => {
    expect(attachmentName('people/acc-admin@oadev.local/20261128_112829_u12-pic.png')).toBe('u12-pic.png');
    expect(attachmentName('report.pdf')).toBe('report.pdf');
  });
});
