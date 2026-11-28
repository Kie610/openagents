import { describe, expect, it } from 'vitest';
import { applyLayout, layoutOf, moveInSidebar, moveOnRail, sameLayout, stepOnRail } from './u16';
import type { Folders } from './u11';

const shown = ['a', 'b', 'c', 'd'];
const f: Folders = { folders: [{ id: 'F', name: 'まとめ', collapsed: false, projects: ['c'] }], order: ['p:a', 'f:F', 'p:b', 'p:d'] };

describe('U16-1 the rail', () => {
  it('reorders a project at the top level', () => {
    expect(moveOnRail(shown, f, { kind: 'project', pid: 'd' }, { zone: 'top', before: 'p:a' }).order).toEqual(['p:d', 'p:a', 'f:F', 'p:b']);
    expect(moveOnRail(shown, f, { kind: 'project', pid: 'a' }, { zone: 'top', before: null }).order).toEqual(['f:F', 'p:b', 'p:d', 'p:a']);
  });
  it('puts a project into a folder and takes it out again', () => {
    const into = moveOnRail(shown, f, { kind: 'project', pid: 'b' }, { zone: 'folder', id: 'F', before: 'c' });
    expect(into.folders[0].projects).toEqual(['b', 'c']);
    expect(into.order).toEqual(['p:a', 'f:F', 'p:d']);
    const out = moveOnRail(shown, into, { kind: 'project', pid: 'c' }, { zone: 'top', before: 'p:a' });
    expect(out.folders[0].projects).toEqual(['b']);
    expect(out.order).toEqual(['p:c', 'p:a', 'f:F', 'p:d']);
  });
  it('moves a folder but never into a folder; a drop on itself changes nothing', () => {
    expect(moveOnRail(shown, f, { kind: 'folder', id: 'F' }, { zone: 'top', before: null }).order).toEqual(['p:a', 'p:b', 'p:d', 'f:F']);
    expect(moveOnRail(shown, f, { kind: 'folder', id: 'F' }, { zone: 'folder', id: 'F', before: null }).folders).toEqual(f.folders);
    expect(moveOnRail(shown, f, { kind: 'project', pid: 'b' }, { zone: 'top', before: 'p:b' }).order).toEqual(['p:a', 'f:F', 'p:b', 'p:d']);
  });
  it('keeps projects that are not shown now (closed) inside their folder', () => {
    const g: Folders = { folders: [{ id: 'F', name: 'x', collapsed: false, projects: ['c', 'gone'] }], order: ['f:F'] };
    expect(moveOnRail(shown, g, { kind: 'project', pid: 'a' }, { zone: 'folder', id: 'F', before: null }).folders[0].projects).toEqual(['c', 'gone', 'a']);
  });
  it('steps up and down for keyboard users, inside a folder too', () => {
    expect(stepOnRail(shown, f, { kind: 'project', pid: 'b' }, -1).order).toEqual(['p:a', 'p:b', 'f:F', 'p:d']);
    expect(stepOnRail(shown, f, { kind: 'project', pid: 'a' }, -1)).toBe(f);   // already first
    const two: Folders = { folders: [{ id: 'F', name: 'x', collapsed: false, projects: ['c', 'b'] }], order: ['p:a', 'f:F', 'p:d'] };
    expect(stepOnRail(shown, two, { kind: 'project', pid: 'b' }, -1).folders[0].projects).toEqual(['b', 'c']);
  });
});

describe('U16-2 categories and channels', () => {
  const side = { categories: [
    { id: 'C1', name: 'a', position: 1, channels: [{ id: 'x' }, { id: 'y' }] },
    { id: 'C2', name: 'b', position: 2, channels: [{ id: 'z' }] },
  ] } as never;
  const L = layoutOf(side);
  it('moves a channel within and across categories, or out to uncategorized', () => {
    expect(moveInSidebar(L, { kind: 'channel', id: 'y' }, { category: 'C1', before: 'x' })).toEqual([{ id: 'C1', channels: ['y', 'x'] }, { id: 'C2', channels: ['z'] }]);
    expect(moveInSidebar(L, { kind: 'channel', id: 'x' }, { category: 'C2', before: null })).toEqual([{ id: 'C1', channels: ['y'] }, { id: 'C2', channels: ['z', 'x'] }]);
    expect(moveInSidebar(L, { kind: 'channel', id: 'z' }, { category: null, before: null })).toEqual([{ id: 'C1', channels: ['x', 'y'] }, { id: 'C2', channels: [] }]);
    expect(moveInSidebar(L, { kind: 'channel', id: 'u' }, { category: 'C2', before: 'z' })).toEqual([{ id: 'C1', channels: ['x', 'y'] }, { id: 'C2', channels: ['u', 'z'] }]);   // from uncategorized
  });
  it('reorders categories; a drop that changes nothing is noticed', () => {
    expect(moveInSidebar(L, { kind: 'category', id: 'C2' }, { category: null, before: 'C1' }).map((c) => c.id)).toEqual(['C2', 'C1']);
    expect(sameLayout(moveInSidebar(L, { kind: 'channel', id: 'x' }, { category: 'C1', before: 'x' }), L)).toBe(true);
  });
});


describe('U16-2 the column at once', () => {
  it('shows the new layout before the server answers', () => {
    const ch = (id: string, extra = {}) => ({ id, name: id, title: id, status: 'active', brief: false, last_event_at: null, threads: [], ...extra });
    const side = {
      project: {} as never, fixed: {} as never,
      categories: [{ id: 'C1', name: 'a', position: 1, channels: [ch('x'), ch('y')] }, { id: 'C2', name: 'b', position: 2, channels: [] }],
      uncategorized: [ch('全体', { brief: true }), ch('通知', { notify: true })],
    };
    const next = applyLayout(side as never, [{ id: 'C2', channels: ['y'] }, { id: 'C1', channels: [] }]);
    expect(next.categories.map((c) => [c.id, c.channels.map((x) => x.id)])).toEqual([['C2', ['y']], ['C1', []]]);
    expect(next.uncategorized.map((x) => x.id)).toEqual(['全体', '通知', 'x']);
  });
});
