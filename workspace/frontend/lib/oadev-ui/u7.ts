/**
 * OAdev new UI — U7 helpers free of React (tested): template JSON and roles,
 * comma lists for the skill overlay and principal scopes.
 */

export type Parsed = { ok: true; value: Record<string, unknown> } | { ok: false; error: string };

/** A template body must be a JSON object (the API stores a dict). */
export function parseJsonObject(text: string): Parsed {
  try {
    const v = JSON.parse(text);
    if (!v || typeof v !== 'object' || Array.isArray(v)) return { ok: false, error: 'JSON のオブジェクト（{ … }）にしてください' };
    return { ok: true, value: v as Record<string, unknown> };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : String(e) };
  }
}

/** The roles a project template binds at expansion: [{key, kind, default?}]. */
export function templateRoles(body: Record<string, unknown> | null | undefined): { key: string; kind: string; default?: string }[] {
  const roles = (body?.roles ?? []) as unknown;
  if (!Array.isArray(roles)) return [];
  return roles
    .filter((r): r is { key: string; kind?: string; default?: string } => !!r && typeof r === 'object' && typeof (r as { key?: unknown }).key === 'string')
    .map((r) => ({ key: r.key, kind: r.kind === 'human' ? 'human' : 'agent', ...(r.default ? { default: r.default } : {}) }));
}

/** Scopes are "METHOD /path": split only on commas, Japanese commas or new lines, never on the space inside one. */
export function splitScopes(text: string): string[] {
  return text.split(/[,、\n]/).map((s) => s.trim().replace(/\s+/g, ' ')).filter(Boolean);
}

/** "a, b  c" → ["a", "b", "c"]: commas, Japanese commas or whitespace; empty parts dropped. */
export function splitList(text: string): string[] {
  const parts = text.includes(',') || text.includes('、') ? text.split(/[,、]/) : text.split(/\s+/);
  return parts.map((s) => s.trim()).filter(Boolean);
}
