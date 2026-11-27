import { describe, expect, it } from 'vitest';
import { dayWindows, HOME_TABS } from './home';
import { hasPanel } from './panel';
import { parseScreen, paths } from './routes';

describe('home v2 (Kie 2026-11-27)', () => {
  it('has three tabs; overview is the default and is not written in the URL', () => {
    expect(HOME_TABS).toEqual(['overview', 'metrics', 'daily']);
    expect(paths.home('w')).toBe('/w/w');
    expect(paths.home('w', { tab: 'overview', sel: 'p1' })).toBe('/w/w?sel=p1');
    expect(paths.home('w', { tab: 'metrics', project: 'p1', range: '30d' })).toBe('/w/w?tab=metrics&project=p1');
    expect(paths.home('w', { tab: 'daily' })).toBe('/w/w?tab=daily');
    expect(paths.cross('w')).toBe('/w/w');
  });

  it('keeps the old URLs: /overview and /inbox still parse', () => {
    expect(parseScreen('/w/w/overview')?.kind).toBe('cross');
    expect(parseScreen('/w/w/inbox')?.kind).toBe('inbox');
  });

  it('opens the right panel on home only for a selected row', () => {
    expect(hasPanel('home', false)).toBe(false);
    expect(hasPanel('home', true)).toBe(true);
  });

  it('cuts today and yesterday at local midnight, back to back', () => {
    const w = dayWindows(new Date(2026, 10, 27, 15, 30));
    expect(new Date(w.today.since).getHours()).toBe(0);
    expect(new Date(w.today.since).getDate()).toBe(27);
    expect(new Date(w.yesterday.since).getDate()).toBe(26);
    expect(w.yesterday.until).toBe(w.today.since);
    const jan1 = dayWindows(new Date(2027, 0, 1, 9));
    expect(new Date(jan1.yesterday.since).getMonth()).toBe(11);       // across the year boundary
  });
});
