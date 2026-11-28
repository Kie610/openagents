'use client';

/**
 * U12-3 keyboard and assistive behaviour for the whole new UI (non-functional inventory §1.1, §3):
 * - tabs: ←/→ (and ↑/↓, Home/End) move between the tabs of any [role=tablist] and select, with one tab in the
 *   Tab order (roving tabindex) — the ARIA tabs pattern, for every tab list at once
 * - Ctrl/⌘+B shows or hides the navigation column; 1–9 open the Nth channel in it; typing while nothing editable
 *   has focus starts a post in the conversation's composer (the legacy UI's habits)
 * - ? opens the list of shortcuts (also from the top bar and Ctrl+K)
 * Radix-managed tab lists (the hosted legacy settings) keep their own handling.
 */
import { useEffect } from 'react';
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog';
import { ot, type OtKey } from '@/lib/oadev-ui/i18n';

const editable = (el: Element | null): boolean =>
  !!el && (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement || el instanceof HTMLSelectElement
    || (el as HTMLElement).isContentEditable || !!el.closest('[role="dialog"], [role="menu"], [cmdk-root]'));

const ownTablists = (root: ParentNode = document) =>
  [...root.querySelectorAll<HTMLElement>('.oaui [role="tablist"]')].filter((l) => !l.closest('.oaui-legacy-host') && l.dataset.slot !== 'tabs-list');

/** One tab of each list in the Tab order: the selected one (else the first). */
function rove() {
  for (const list of ownTablists()) {
    const tabs = [...list.querySelectorAll<HTMLElement>('[role="tab"]')];
    const sel = tabs.find((t) => t.getAttribute('aria-selected') === 'true') ?? tabs[0];
    for (const t of tabs) {
      const want = t === sel ? '0' : '-1';
      if (t.getAttribute('tabindex') !== want) t.setAttribute('tabindex', want);
    }
  }
}

export function useGlobalKeys({ toggleNav, openShortcuts }: { toggleNav: () => void; openShortcuts: () => void }) {
  useEffect(() => {
    rove();
    const mo = new MutationObserver(() => rove());
    mo.observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ['aria-selected'] });
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      // tabs
      if (t?.getAttribute('role') === 'tab' && !e.ctrlKey && !e.metaKey && !e.altKey) {
        const list = t.closest<HTMLElement>('[role="tablist"]');
        if (list && !list.closest('.oaui-legacy-host') && list.dataset.slot !== 'tabs-list') {
          const tabs = [...list.querySelectorAll<HTMLElement>('[role="tab"]')];
          const i = tabs.indexOf(t);
          const next = e.key === 'ArrowRight' || e.key === 'ArrowDown' ? tabs[(i + 1) % tabs.length]
            : e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? tabs[(i - 1 + tabs.length) % tabs.length]
              : e.key === 'Home' ? tabs[0] : e.key === 'End' ? tabs[tabs.length - 1] : null;
          if (next) { e.preventDefault(); next.focus(); next.click(); return; }
        }
      }
      if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'b') { e.preventDefault(); toggleNav(); return; }
      if (e.ctrlKey || e.metaKey || e.altKey || e.isComposing || editable(document.activeElement)) return;
      if (e.key === '?') { e.preventDefault(); openShortcuts(); return; }
      if (/^[1-9]$/.test(e.key)) {
        const links = [...document.querySelectorAll<HTMLElement>('.oaui-col2 [data-jump]')];
        const link = links[Number(e.key) - 1];
        if (link) { e.preventDefault(); link.click(); }
        return;
      }
      // a printable character starts a post: the composer takes the focus (and the character)
      if (e.key.length === 1 && e.key !== ' ') {
        const box = document.querySelector<HTMLTextAreaElement>('.oaui-composer textarea');
        if (box && !box.disabled) box.focus();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => { window.removeEventListener('keydown', onKey); mo.disconnect(); };
  }, [toggleNav, openShortcuts]);
}

const SHORTCUTS: { keys: string; what: OtKey }[] = [
  { keys: 'Ctrl / ⌘ + K', what: 'keys.search' },
  { keys: 'Ctrl / ⌘ + B', what: 'keys.nav' },
  { keys: '1 – 9', what: 'keys.jump' },
  { keys: 'a – z', what: 'keys.type' },
  { keys: 'Enter / Shift + Enter', what: 'keys.send' },
  { keys: '← → / Home / End', what: 'keys.tabs' },
  { keys: 'j k / a / r / o', what: 'keys.inbox' },
  { keys: '?', what: 'keys.help' },
];

export function ShortcutsDialog({ onClose }: { onClose: () => void }) {
  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className="oaui oaui-dialog" data-dialog="shortcuts">
        <DialogTitle>{ot('keys.title')}</DialogTitle>
        <table className="oaui-table oaui-keys">
          <tbody>
            {SHORTCUTS.map((s) => (
              <tr key={s.keys}><th scope="row"><kbd>{s.keys}</kbd></th><td>{ot(s.what)}</td></tr>
            ))}
          </tbody>
        </table>
        <p className="oaui-muted">{ot('keys.note')}</p>
      </DialogContent>
    </Dialog>
  );
}
