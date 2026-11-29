'use client';

/**
 * Kie (U22 rework 4): a composer textarea whose mentions are coloured while they are typed. A mirror layer behind
 * the (transparent) textarea repeats the text with the same box, font and wrapping, and paints only the mention
 * spans; the textarea stays the real input (caret, selection, IME, paste are untouched). The mirror follows the
 * textarea's scroll and size.
 */
import { forwardRef, useCallback, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, type TextareaHTMLAttributes } from 'react';
import { mentionSpans } from '@/lib/oadev-ui/u22';

const COPIED = ['fontFamily', 'fontSize', 'fontWeight', 'fontStyle', 'lineHeight', 'letterSpacing', 'wordSpacing', 'tabSize',
  'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft', 'borderTopWidth', 'borderRightWidth', 'borderBottomWidth',
  'borderLeftWidth', 'textIndent', 'textTransform'] as const;

type Props = Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, 'value'> & { value: string; handles: string[] };

export const MentionTextarea = forwardRef<HTMLTextAreaElement, Props>(function MentionTextarea({ value, handles, onScroll, className, ...rest }, ref) {
  const ta = useRef<HTMLTextAreaElement>(null);
  const back = useRef<HTMLDivElement>(null);
  useImperativeHandle(ref, () => ta.current as HTMLTextAreaElement);
  const sync = useCallback(() => {
    const t = ta.current, b = back.current;
    if (!t || !b) return;
    const cs = getComputedStyle(t);
    for (const k of COPIED) (b.style as unknown as Record<string, string>)[k] = cs[k];
    b.style.borderStyle = 'solid';
    b.style.borderColor = 'transparent';
    b.style.width = `${t.offsetWidth}px`;
    b.style.height = `${t.offsetHeight}px`;
    b.scrollTop = t.scrollTop;
    b.scrollLeft = t.scrollLeft;
  }, []);
  useLayoutEffect(sync);
  useEffect(() => {
    const t = ta.current;
    if (!t || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(sync);
    ro.observe(t);
    return () => ro.disconnect();
  }, [sync]);
  const parts = useMemo(() => {
    const spans = mentionSpans(value, handles);
    const out: { text: string; hit: boolean }[] = [];
    let at = 0;
    for (const s of spans) {
      if (s.start > at) out.push({ text: value.slice(at, s.start), hit: false });
      out.push({ text: value.slice(s.start, s.end), hit: true });
      at = s.end;
    }
    out.push({ text: value.slice(at) + '\n', hit: false });   // a trailing newline keeps the last line's height
    return out;
  }, [value, handles]);
  return (
    <div className="oaui-hl-wrap" data-mention-hl>
      <div ref={back} className="oaui-hl-back" aria-hidden>
        {parts.map((p, i) => (p.hit ? <mark key={i} className="oaui-hl-mention" data-hl-mention>{p.text}</mark> : <span key={i}>{p.text}</span>))}
      </div>
      <textarea ref={ta} value={value} className={`oaui-hl-input${className ? ` ${className}` : ''}`}
        onScroll={(ev) => { sync(); onScroll?.(ev); }} {...rest} />
    </div>
  );
});
