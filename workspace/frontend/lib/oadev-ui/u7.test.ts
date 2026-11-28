import { describe, expect, it } from 'vitest';
import { DEFAULT_SHELL, effectiveShell } from './client';
import { hasPanel } from './panel';
import { parseScreen, paths } from './routes';
import { parseJsonObject, splitList, splitScopes, templateRoles } from './u7';

describe('U7 settings routes', () => {
  it('has one URL per section and opens on templates', () => {
    expect(paths.settings('w')).toBe('/w/w/settings/templates');
    expect(paths.settings('w', 'principals', { from: '/w/w/p/p/tasks' })).toBe('/w/w/settings/principals?from=%2Fw%2Fw%2Fp%2Fp%2Ftasks');
    expect(parseScreen('/w/w/settings')).toEqual({ kind: 'settings', ws: 'w', itemId: 'templates' });
    expect(parseScreen('/w/w/settings/envs')).toEqual({ kind: 'settings', ws: 'w', itemId: 'envs' });
    expect(parseScreen('/w/w/settings/nope')?.itemId).toBe('templates');
  });

  it('has no right panel (the whole screen is the settings)', () => {
    expect(hasPanel('settings', true)).toBe(false);
  });
});

describe('U7 helpers', () => {
  it('accepts only a JSON object as a template body', () => {
    expect(parseJsonObject('{"items": []}')).toEqual({ ok: true, value: { items: [] } });
    expect(parseJsonObject('[1]').ok).toBe(false);
    expect(parseJsonObject('null').ok).toBe(false);
    expect(parseJsonObject('{').ok).toBe(false);
  });

  it('reads the roles a project template binds', () => {
    expect(templateRoles({ roles: [{ key: 'lead', kind: 'agent', default: 'bit' }, { key: 'owner', kind: 'human' }, { nope: 1 }, 'x'] }))
      .toEqual([{ key: 'lead', kind: 'agent', default: 'bit' }, { key: 'owner', kind: 'human' }]);
    expect(templateRoles({ items: [] })).toEqual([]);
    expect(templateRoles(null)).toEqual([]);
  });

  it('keeps a scope whole: "POST /v1/x" is one scope', () => {
    expect(splitScopes('POST /v1/oadev/usage')).toEqual(['POST /v1/oadev/usage']);
    expect(splitScopes('POST  /v1/a,GET /v1/b\n* /v1/')).toEqual(['POST /v1/a', 'GET /v1/b', '* /v1/']);
    expect(splitScopes(' ')).toEqual([]);
  });

  it('splits lists on commas (keeping spaces inside a scope) or on spaces', () => {
    expect(splitList('POST /v1/oadev/usage, GET /v1/oadev/inbox')).toEqual(['POST /v1/oadev/usage', 'GET /v1/oadev/inbox']);
    expect(splitList('design、test')).toEqual(['design', 'test']);
    expect(splitList(' a  b ')).toEqual(['a', 'b']);
    expect(splitList('')).toEqual([]);
  });
});

describe('the shell (Kie 2026-11-28, stage 2: the legacy UI is off)', () => {
  it('is always the new UI, even when legacy was saved before', () => {
    expect(DEFAULT_SHELL).toBe('new');
    expect(effectiveShell(null)).toBe('new');
    expect(effectiveShell(undefined)).toBe('new');
    expect(effectiveShell('new')).toBe('new');
    expect(effectiveShell('legacy')).toBe('new');         // stage 2: no longer honoured
  });
});
