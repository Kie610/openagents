/**
 * U15-8 (Kie): copying works where the browser gives no clipboard API. navigator.clipboard exists only in a secure
 * context (https, localhost); the trial is reached over plain http by address, so 「リンクをコピー」 failed there. The
 * old way (a hidden text box + execCommand('copy')) still works on a user's click.
 */
export async function copyText(value: string): Promise<void> {
  if (typeof navigator !== 'undefined' && navigator.clipboard && (typeof window === 'undefined' || window.isSecureContext)) {
    try { await navigator.clipboard.writeText(value); return; } catch { /* fall back below */ }
  }
  const box = document.createElement('textarea');
  box.value = value;
  box.setAttribute('readonly', '');
  box.style.position = 'fixed';
  box.style.top = '-1000px';
  box.style.opacity = '0';
  document.body.appendChild(box);
  const keep = document.activeElement as HTMLElement | null;
  box.select();
  box.setSelectionRange(0, value.length);
  let ok = false;
  try { ok = document.execCommand('copy'); } finally {
    box.remove();
    keep?.focus?.();
  }
  if (!ok) throw new Error('copy refused');
}
