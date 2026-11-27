/**
 * OAdev new UI — Ctrl+K name search, client side (U0b). Full-text search is a
 * later stage; this only matches names and titles already loaded.
 */
export interface SearchItem {
  id: string;
  group: 'screens' | 'projects' | 'channels';
  label: string;
  hint?: string;
  href: string;
}

function norm(s: string): string {
  return s.normalize('NFKC').toLowerCase().replace(/\s+/g, '');
}

/** Items whose label (or hint) contains every word of the query; label-prefix hits first. */
export function searchItems(items: SearchItem[], query: string, limit = 30): SearchItem[] {
  const words = query.trim().split(/\s+/).filter(Boolean).map(norm);
  if (words.length === 0) return items.slice(0, limit);
  const scored: { item: SearchItem; score: number }[] = [];
  for (const item of items) {
    const label = norm(item.label);
    const hay = label + ' ' + norm(item.hint || '');
    if (!words.every((w) => hay.includes(w))) continue;
    scored.push({ item, score: label.startsWith(words[0]) ? 0 : label.includes(words[0]) ? 1 : 2 });
  }
  return scored.sort((a, b) => a.score - b.score).slice(0, limit).map((s) => s.item);
}
