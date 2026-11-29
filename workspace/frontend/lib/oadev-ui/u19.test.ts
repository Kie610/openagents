import { describe, expect, it } from 'vitest';
import { buildTree, canMoveUnder, repliesAsTeam, subtreeIds, validHandle, type OrgUnit } from './u19';

const u = (id: string, parent: string | null, position = 0, name = id): OrgUnit =>
  ({ id, parent_id: parent, name, handle: name, position, phase: null, template_key: null, representative: null });

describe('U19 the organisation tree', () => {
  const units = [u('top', null), u('design', 'top', 1, '設計'), u('impl', 'top', 2, '実装'), u('test', 'top', 3, 'テスト'), u('fe', 'impl', 1)];
  it('builds the tree with siblings in order and depths', () => {
    const t = buildTree(units);
    expect(t.map((n) => n.id)).toEqual(['top']);
    expect(t[0].children.map((n) => n.id)).toEqual(['design', 'impl', 'test']);
    expect(t[0].children[1].children[0]).toMatchObject({ id: 'fe', depth: 3 });
    expect(buildTree([u('orphan', 'gone')]).map((n) => n.id)).toEqual(['orphan']);   // a missing parent: a root
  });
  it('never moves a role under itself or its own roles, and keeps at most 5 levels', () => {
    expect(subtreeIds(units, 'impl')).toEqual(new Set(['impl', 'fe']));
    expect(canMoveUnder(units, 'impl', 'fe')).toBe(false);
    expect(canMoveUnder(units, 'impl', 'impl')).toBe(false);
    expect(canMoveUnder(units, 'fe', 'design')).toBe(true);
    expect(canMoveUnder(units, 'design', null)).toBe(true);
    const deep = [u('a', null), u('b', 'a'), u('c', 'b'), u('d', 'c'), u('e', 'd'), u('x', null), u('y', 'x')];
    expect(canMoveUnder(deep, 'x', 'd')).toBe(false);   // d is level 4; x with its child y would reach 6
    expect(canMoveUnder(deep, 'y', 'd')).toBe(true);    // y alone: level 5
  });
  it('a handle is one word', () => {
    expect(validHandle('調査')).toBe(true);
    expect(validHandle('design-lead')).toBe(true);
    expect(validHandle('調 査')).toBe(false);
    expect(validHandle('a@b')).toBe(false);
    expect(validHandle('')).toBe(false);
  });
});

describe('U19 a reply as the team', () => {
  it('marks the representative\'s reply to a team mention, nobody else\'s', () => {
    const ask = { id: 'a', source: 'human:kie@x', metadata: { oadev_team: [{ name: '調査', representative: { kind: 'agent', ref: 'gem' } }] } };
    const posts = [ask,
      { id: 'b', source: 'openagents:gem', metadata: { reply_to: { message_id: 'a' } } },
      { id: 'c', source: 'openagents:other', metadata: { reply_to: { message_id: 'a' } } },
      { id: 'd', source: 'openagents:gem', metadata: {} }];
    const m = repliesAsTeam(posts);
    expect([...m.entries()]).toEqual([['b', '調査']]);
    expect(repliesAsTeam([{ id: 'x', source: 'human:y' }]).size).toBe(0);
  });
});
