import { useEffect, useRef, useState } from "react";

import { APP_NAME } from "../../i18n/he";
import { loadSession } from "../../stores/session";
import { storage, useApp } from "../../stores/app";

export const SPLASH_MIN_MS = 600;
export const SPLASH_FADE_MS = 320;
export const SPLASH_MAX_MS = 6000;      // never trap the editor behind the splash: a slow engine is the status pill's job

/** Waveform bar heights (0..1): a hand-tuned speech envelope, not random, so every launch looks the same. */
const BARS = [0.35, 0.6, 0.45, 0.8, 0.55, 0.95, 0.7, 0.5, 0.85, 0.4, 0.65, 0.9, 0.5, 0.75, 0.45, 0.6, 0.3];

/** Has the first load settled? The engine answered (or is known down) and the project list of the saved workspace arrived. */
export function bootSettled(s: { engine: { health: string }; projectsLoaded: boolean }, savedWorkspace: string | null): boolean {
  if (s.engine.health === "down") return true;
  return s.engine.health === "ready" && (s.projectsLoaded || !savedWorkspace);
}

/** Full-viewport launch splash: a light-speed playhead sweeps across a waveform into the studio emblem, the Hebrew title fades in.
 *  Pure SVG + CSS (index.css `.splash-*`), at least SPLASH_MIN_MS on screen, then a smooth fade; reduced motion = static frame. */
export function Splash() {
  const saved = useRef<string | null>(loadSession(storage()).workspace);
  const settled = useApp((s) => bootSettled(s, saved.current));
  const [minDone, setMinDone] = useState(false);
  const [maxDone, setMaxDone] = useState(false);
  const [phase, setPhase] = useState<"show" | "leaving" | "gone">("show");
  useEffect(() => {
    const a = setTimeout(() => setMinDone(true), SPLASH_MIN_MS);
    const b = setTimeout(() => setMaxDone(true), SPLASH_MAX_MS);
    return () => { clearTimeout(a); clearTimeout(b); };
  }, []);
  useEffect(() => {
    if (phase === "show" && minDone && (settled || maxDone)) setPhase("leaving");
  }, [phase, minDone, settled, maxDone]);
  useEffect(() => {                                     // its own effect: the fade timer must survive the phase change that started it
    if (phase !== "leaving") return;
    const t = setTimeout(() => setPhase("gone"), SPLASH_FADE_MS);
    return () => clearTimeout(t);
  }, [phase]);
  if (phase === "gone") return null;
  const w = 220, gap = w / BARS.length;
  return (
    <div data-testid="splash" data-leaving={phase === "leaving"} role="status" aria-label="הסטודיו נטען"
         className="splash fixed inset-0 z-[100] flex flex-col items-center justify-center gap-6 bg-ink-950">
      <svg width="260" height="120" viewBox="0 0 260 120" aria-hidden="true">
        <defs>
          <linearGradient id="sp-beam" x1="0" x2="1">
            <stop offset="0" stopColor="#5B9BFF" stopOpacity="0" />
            <stop offset="0.8" stopColor="#5B9BFF" stopOpacity="0.55" />
            <stop offset="1" stopColor="#E6F0FF" stopOpacity="1" />
          </linearGradient>
          <radialGradient id="sp-core">
            <stop offset="0" stopColor="#3F7FF0" stopOpacity="0.5" />
            <stop offset="1" stopColor="#3F7FF0" stopOpacity="0" />
          </radialGradient>
        </defs>
        <g transform="translate(20 0)">
          {BARS.map((h, i) => (
            <rect key={i} className="splash-bar" x={i * gap + 2} y={60 - h * 34} width={gap - 5} height={h * 68} rx="2.5"
                  fill="#262D3A" style={{ animationDelay: `${i * 45}ms` }} />
          ))}
          <g className="splash-beam">
            <rect x="-40" y="18" width="40" height="84" fill="url(#sp-beam)" opacity="0.35" />
            <rect x="-1.5" y="14" width="3" height="92" rx="1.5" fill="#E6F0FF" />
          </g>
        </g>
        <g className="splash-emblem" transform="translate(130 60)">
          <circle r="30" fill="url(#sp-core)" />
          <circle r="17" fill="#11141B" stroke="#5B9BFF" strokeWidth="1.5" />
          <path d="M-5 -8 L9 0 L-5 8 Z" fill="#E6F0FF" />
        </g>
      </svg>
      <div className="splash-title text-center">
        <div className="text-[22px] font-semibold tracking-tight text-slate-100">{APP_NAME}</div>
        <div className="mt-1 text-[12px] text-slate-500">מכין את חדר העריכה…</div>
      </div>
    </div>
  );
}
