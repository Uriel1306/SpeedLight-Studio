import { useCallback, useEffect, useRef, useState } from "react";

import { atRangeEnd, clamp, clockLabel, RATES, SKIP_SEC, toVtt, type Cue, type Span } from "../../lib/player";
import { Bidi } from "../common/ui";

export interface VideoPlayerProps {
  src: string | null;
  /** Media-time window to play: seek to `start` on load, auto-stop (or loop) at `end`. Default: the whole file. */
  range?: Span | null;
  /** Subtitle cues in MEDIA time (the caller re-bases them for clips). */
  cues?: Cue[];
  /** Cut gaps in MEDIA time, drawn on the progress bar. */
  markers?: Span[];
  loopable?: boolean;
  label?: string;
  /** Called with the media time while playing / seeking (the Review timeline's live playhead). */
  onClock?: (t: number) => void;
  /** Seek on demand: a new `n` jumps to `t` (media time, clamped to the range). */
  seekTo?: { t: number; n: number } | null;
}

/** Hebrew player: speed, ±5 s, volume, loop, live WebVTT subtitles, cut markers, Space / ArrowLeft / ArrowRight. */
export function VideoPlayer({ src, range = null, cues = [], markers = [], loopable = false, label = "נגן וידאו", onClock, seekTo = null }: VideoPlayerProps) {
  const ref = useRef<HTMLVideoElement>(null);
  const [t, setT] = useState(0);
  const [dur, setDur] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [rate, setRate] = useState<number>(1);
  const [volume, setVolume] = useState(1);
  const [loop, setLoop] = useState(loopable);
  const [subs, setSubs] = useState(true);
  const lo = range?.start ?? 0;
  const hi = range && Number.isFinite(range.end) ? range.end : dur;
  const [vtt, setVtt] = useState<string | null>(null);
  useEffect(() => {                                            // created and revoked by the same effect: StrictMode's mount/unmount/mount can never leave a dead URL
    if (!cues.length) { setVtt(null); return; }
    const u = URL.createObjectURL(new Blob([toVtt(cues)], { type: "text/vtt" }));
    setVtt(u);
    return () => URL.revokeObjectURL(u);
  }, [cues]);

  const seek = useCallback((to: number) => {
    const v = ref.current;
    if (!v) return;
    v.currentTime = clamp(to, lo, hi || to);
    setT(v.currentTime);
  }, [lo, hi]);
  useEffect(() => { if (seekTo) seek(seekTo.t); }, [seekTo?.n]);             // eslint-disable-line react-hooks/exhaustive-deps
  const toggle = useCallback(() => {
    const v = ref.current;
    if (!v) return;
    if (v.paused) {
      if (hi && v.currentTime >= hi - 0.05) v.currentTime = lo;
      v.play().catch(() => undefined);
    } else v.pause();
  }, [lo, hi]);

  useEffect(() => { setLoop(loopable); }, [loopable, src, range?.start, range?.end]);
  useEffect(() => { if (ref.current) ref.current.playbackRate = rate; }, [rate, src]);
  useEffect(() => { if (ref.current) ref.current.volume = volume; }, [volume, src]);
  useEffect(() => {                                            // a new selection: jump to its start and play
    const v = ref.current;
    if (!v || !src) return;
    const go = () => { v.currentTime = lo; setT(lo); v.play()?.catch(() => undefined); };
    if (v.readyState >= 1) go();
    else v.addEventListener("loadedmetadata", go, { once: true });
    return () => v.removeEventListener("loadedmetadata", go);
  }, [src, lo, range?.end]);
  useEffect(() => {                                            // the cue track follows the toggle
    const tracks = ref.current?.textTracks;
    if (tracks) for (let i = 0; i < tracks.length; i++) tracks[i]!.mode = "hidden";      // the overlay below draws the cue: one fixed baseline, never a jumping native box
  }, [subs, vtt]);
  const activeCue = subs ? cues.find((c) => t >= c.start && t < c.end) : undefined;

  const onTime = () => {
    const v = ref.current;
    if (!v) return;
    setT(v.currentTime);
    onClock?.(v.currentTime);
    const end = atRangeEnd(v.currentTime, range, loop);
    if (end === "loop") v.currentTime = lo;
    else if (end === "stop") { v.pause(); v.currentTime = hi; }
  };
  const onKey = (e: React.KeyboardEvent) => {
    if ((e.target as HTMLElement).closest("input,select,textarea,button")) return;       // never steal keys from a control
    if (e.key === " ") { e.preventDefault(); toggle(); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); seek((ref.current?.currentTime ?? 0) - SKIP_SEC); }
    else if (e.key === "ArrowRight") { e.preventDefault(); seek((ref.current?.currentTime ?? 0) + SKIP_SEC); }
  };

  const span = Math.max(0.001, hi - lo);
  const pct = (x: number) => `${clamp(((x - lo) / span) * 100, 0, 100)}%`;
  if (!src) return <p className="text-sm text-slate-400">בחרו קטע, קליפ או קובץ תוצר כדי לנגן אותו כאן.</p>;
  const ctl = "inline-flex h-7 min-w-[2rem] items-center justify-center rounded-md px-2 text-slate-200 hover:bg-white/[0.08]";
  return (
    <div data-testid="player" tabIndex={0} onKeyDown={onKey} aria-label={label}
         className={`overflow-hidden rounded-xl bg-black outline-none focus-visible:ring-2 focus-visible:ring-brand-400 ${playing ? "shadow-glow" : "shadow-elev-2"}`}>
      <div className="relative">
      <video ref={ref} data-testid="review-player" src={src} className="aspect-video w-full bg-black" playsInline
             onTimeUpdate={onTime} onLoadedMetadata={(e) => setDur(e.currentTarget.duration)} onPlay={() => setPlaying(true)} onPause={() => setPlaying(false)} onClick={toggle}>
        {vtt && <track kind="subtitles" srcLang="he" label="עברית" src={vtt} default />}
      </video>
      <div data-testid="caption-overlay" className="pointer-events-none absolute inset-x-4 bottom-12 flex h-16 flex-col justify-end">
        {activeCue && <p dir="auto" className="line-clamp-2 text-center text-[15px] font-semibold leading-snug text-white [text-shadow:0_1px_3px_#000]">{activeCue.text}</p>}
      </div>
      </div>
      <div className="space-y-1.5 bg-ink-900 px-3 pb-2 pt-1.5">
        <div dir="ltr" className="relative h-3">                       {/* time runs left to right, like the media itself */}
          <div className="absolute inset-x-0 top-1 h-1 rounded-full bg-white/[0.1]" />
          {markers.map((m, i) => <div key={i} data-testid="cut-marker" title="קטע שנחתך" className="absolute top-0.5 h-2 rounded-sm bg-red-500/70" style={{ left: pct(m.start), width: `max(2px, ${clamp(((m.end - m.start) / span) * 100, 0, 100)}%)` }} />)}
          <div className="absolute top-1 h-1 rounded-full bg-brand-400" style={{ left: 0, width: pct(t) }} />
          <input type="range" aria-label="מיקום בנגן" min={lo} max={hi || 1} step={0.05} value={clamp(t, lo, hi || 1)} onChange={(e) => seek(Number(e.target.value))}
                 className="absolute inset-0 h-3 w-full cursor-pointer opacity-0" />
        </div>
        <div className="flex flex-wrap items-center gap-1.5 text-[12px] text-slate-300">
          <button type="button" aria-label={playing ? "השהיה" : "ניגון"} className={ctl} onClick={toggle}>{playing ? "⏸" : "▶"}</button>
          <button type="button" aria-label="אחורה 5 שניות" className={ctl} onClick={() => seek((ref.current?.currentTime ?? 0) - SKIP_SEC)}><Bidi mono>−5</Bidi></button>
          <button type="button" aria-label="קדימה 5 שניות" className={ctl} onClick={() => seek((ref.current?.currentTime ?? 0) + SKIP_SEC)}><Bidi mono>+5</Bidi></button>
          <span className="px-1 text-slate-400"><Bidi mono>{clockLabel(t - lo)} / {clockLabel(span)}</Bidi></span>
          <span className="flex-1" />
          <button type="button" aria-label="כתוביות" aria-pressed={subs && !!vtt} disabled={!vtt} onClick={() => setSubs(!subs)}
                  className={`${ctl} gap-1 disabled:opacity-35 ${subs && vtt ? "bg-white/[0.1] text-slate-100" : "text-slate-400"}`}>כתוביות (CC)</button>
          <label className={`${ctl} gap-1`}><input type="checkbox" aria-label="חזרה בלולאה" checked={loop} onChange={(e) => setLoop(e.target.checked)} />לולאה</label>
          <label className="flex items-center gap-1">מהירות
            <select aria-label="מהירות ניגון" value={rate} onChange={(e) => setRate(Number(e.target.value))} className="px-1 py-0.5 text-[12px]">
              {RATES.map((r) => <option key={r} value={r}>{r}x</option>)}
            </select>
          </label>
          <label className="flex items-center gap-1">עוצמה
            <input type="range" aria-label="עוצמת קול" min={0} max={1} step={0.05} value={volume} onChange={(e) => setVolume(Number(e.target.value))} className="w-20" />
          </label>
        </div>
      </div>
    </div>
  );
}
