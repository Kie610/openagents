import { describe, expect, it } from 'vitest';
import { applyLayout, layoutOf, moveInSidebar, moveOnRail, orderBody, sameLayout, stepOnRail, UNCAT } from './u16';
import type { Folders } from './u11';
import { sidebarChannels, withoutPinned } from './client';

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
  ], uncategorized: [{ id: 'u' }, { id: 'v' }] } as never;
  const L = layoutOf(side);
  const U = (...ids: string[]) => ({ id: UNCAT, channels: ids });
  it('moves a channel within and across categories, and to / from / within the uncategorized section', () => {
    expect(moveInSidebar(L, { kind: 'channel', id: 'y' }, { category: 'C1', before: 'x' })).toEqual([{ id: 'C1', channels: ['y', 'x'] }, { id: 'C2', channels: ['z'] }, U('u', 'v')]);
    expect(moveInSidebar(L, { kind: 'channel', id: 'x' }, { category: 'C2', before: null })).toEqual([{ id: 'C1', channels: ['y'] }, { id: 'C2', channels: ['z', 'x'] }, U('u', 'v')]);
    expect(moveInSidebar(L, { kind: 'channel', id: 'z' }, { category: null, before: 'v' })).toEqual([{ id: 'C1', channels: ['x', 'y'] }, { id: 'C2', channels: [] }, U('u', 'z', 'v')]);
    expect(moveInSidebar(L, { kind: 'channel', id: 'u' }, { category: 'C2', before: 'z' })).toEqual([{ id: 'C1', channels: ['x', 'y'] }, { id: 'C2', channels: ['u', 'z'] }, U('v')]);
    expect(moveInSidebar(L, { kind: 'channel', id: 'v' }, { category: null, before: 'u' })).toEqual([{ id: 'C1', channels: ['x', 'y'] }, { id: 'C2', channels: ['z'] }, U('v', 'u')]);   // case B
  });
  it('reorders categories, the uncategorized section staying last; a drop that changes nothing is noticed', () => {
    expect(moveInSidebar(L, { kind: 'category', id: 'C2' }, { category: null, before: 'C1' }).map((c) => c.id)).toEqual(['C2', 'C1', UNCAT]);
    expect(moveInSidebar(L, { kind: 'category', id: 'C1' }, { category: null, before: null }).map((c) => c.id)).toEqual(['C2', 'C1', UNCAT]);
    expect(sameLayout(moveInSidebar(L, { kind: 'channel', id: 'x' }, { category: 'C1', before: 'x' }), L)).toBe(true);
  });
  it('splits a layout into what the order API takes', () => {
    expect(orderBody(L)).toEqual({ categories: [{ id: 'C1', channels: ['x', 'y'] }, { id: 'C2', channels: ['z'] }], uncategorized: ['u', 'v'] });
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
    const next = applyLayout(side as never, [{ id: 'C2', channels: ['y'] }, { id: 'C1', channels: [] }, { id: UNCAT, channels: ['通知', 'x', '全体'] }]);
    expect(next.categories.map((c) => [c.id, c.channels.map((x) => x.id)])).toEqual([['C2', ['y']], ['C1', []]]);
    expect(next.uncategorized.map((x) => x.id)).toEqual(['通知', 'x', '全体']);   // in the arranged order (case B)
  });
});

describe('U18 the fixed section', () => {
  it('counts the brief channel and #通知 among the project channels, first', () => {
    const ch = (id: string) => ({ id, name: id, title: id, status: 'active', brief: false, last_event_at: null, threads: [] });
    // the server also lists them where they are (additive, for API clients): the screen counts each channel once
    const side = { pinned: [ch('全体'), ch('通知')], categories: [{ id: 'C', name: 'c', position: 1, channels: [ch('x'), ch('通知')] }], uncategorized: [ch('全体'), ch('y')] };
    expect(sidebarChannels(side as never).map((c) => c.id)).toEqual(['全体', '通知', 'x', 'y']);
    expect(withoutPinned(side as never, side.uncategorized as never).map((c) => c.id)).toEqual(['y']);
    expect(withoutPinned(side as never, side.categories[0].channels as never).map((c) => c.id)).toEqual(['x']);
    // the saved layout keeps them where they are, so a drag never moves them in the data
    expect(layoutOf(side as never).flatMap((e) => e.channels)).toEqual(['x', '通知', '全体', 'y']);
  });
});
