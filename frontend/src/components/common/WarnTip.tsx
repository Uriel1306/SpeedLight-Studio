import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

const GAP = 6;

/** A yellow warning triangle whose explanation opens above everything (a scrolling list would clip it). A `span`, because the rows it sits in are buttons.
 *  The position is a percentage of the measured layer, so the page zoom ("text size") and RTL cancel out. */
export function WarnTip({ text, testId, focusable = false }: { text: string; testId?: string; focusable?: boolean }) {
  const icon = useRef<HTMLSpanElement>(null);
  const [open, setOpen] = useState(false);
  const close = useCallback(() => setOpen(false), []);
  useEffect(() => {
    if (!open) return;
    window.addEventListener("scroll", close, true);                  // capture: a scroll of any list, not only of the page
    window.addEventListener("resize", close);
    return () => { window.removeEventListener("scroll", close, true); window.removeEventListener("resize", close); };
  }, [open, close]);
  return (
    <span ref={icon} role="img" aria-label={text} title={open ? undefined : text} data-testid={testId} tabIndex={focusable ? 0 : undefined}
          onMouseEnter={() => setOpen(true)} onMouseLeave={close} onFocus={() => setOpen(true)} onBlur={close} className="inline-flex shrink-0 cursor-help text-yellow-300">
      <svg viewBox="0 0 20 20" width="15" height="15" fill="currentColor" aria-hidden="true"><path fillRule="evenodd" d="M8.6 2.9a1.6 1.6 0 0 1 2.8 0l6.4 11.6A1.6 1.6 0 0 1 16.4 17H3.6a1.6 1.6 0 0 1-1.4-2.5L8.6 2.9ZM10 7a.9.9 0 0 0-.9.9v3.2a.9.9 0 0 0 1.8 0V7.9A.9.9 0 0 0 10 7Zm0 6.2a1 1 0 1 0 0 2 1 1 0 0 0 0-2Z" /></svg>
      {open && icon.current && createPortal(<Tip anchor={icon.current} text={text} />, document.body)}
    </span>
  );
}

function Tip({ anchor, text }: { anchor: HTMLElement; text: string }) {
  const layer = useRef<HTMLDivElement>(null);
  const tip = useRef<HTMLDivElement>(null);
  const [at, setAt] = useState<{ left: string; top: string } | null>(null);
  useLayoutEffect(() => {
    const box = layer.current!.getBoundingClientRect();
    const a = anchor.getBoundingClientRect();
    const t = tip.current!.getBoundingClientRect();
    const clamp = (v: number, size: number, room: number) => Math.max(GAP, Math.min(v, room - size - GAP));
    const above = a.top - box.top - t.height - GAP;
    const left = clamp(a.left + a.width / 2 - box.left - t.width / 2, t.width, box.width);
    const top = clamp(above >= GAP ? above : a.bottom - box.top + GAP, t.height, box.height);
    const pct = (v: number, of: number) => `${of > 0 ? (v / of) * 100 : 0}%`;
    setAt({ left: pct(left, box.width), top: pct(top, box.height) });
  }, [anchor, text]);
  return (
    <div ref={layer} data-testid="warn-tip-layer" className="pointer-events-none fixed inset-0 z-50">
      <div ref={tip} role="tooltip" dir="rtl" style={at ?? { left: 0, top: 0, visibility: "hidden" }}
           className="absolute w-max max-w-[16rem] rounded-md bg-ink-800 px-2.5 py-1.5 text-[12px] leading-snug text-yellow-200 shadow-elev-3 ring-1 ring-inset ring-yellow-400/30">{text}</div>
    </div>
  );
}
