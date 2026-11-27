/**
 * OAdev new UI — home v2 (Kie, 2026-11-27): the home tabs and the daily windows.
 */
export const HOME_TABS = ['overview', 'metrics', 'daily'] as const;
export type HomeTab = (typeof HOME_TABS)[number];

/** Today and yesterday in the person's local time, as summary windows (since < at <= until). */
export function dayWindows(now: Date): { today: { since: string }; yesterday: { since: string; until: string } } {
  const today0 = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const yday0 = new Date(today0.getFullYear(), today0.getMonth(), today0.getDate() - 1);
  return { today: { since: today0.toISOString() }, yesterday: { since: yday0.toISOString(), until: today0.toISOString() } };
}
