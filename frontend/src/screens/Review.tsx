import { useEffect, useMemo, useState } from "react";

import { Badge, Bidi, Button, Card } from "../components/common/ui";
import { MoreShortsPanel } from "../components/hub/MoreShortsPanel";
import { ReadOnlyFileViewer } from "../components/hub/ReadOnlyFileViewer";
import { codeText, formatClock, MARKER_HE, OUTPUT_HE, TAG_HE } from "../i18n/he";
import * as engine from "../engine";
import { actions, nav, useApp } from "../stores/app";
import { metricStrip } from "../stores/metrics";
import { VideoPlayer } from "../components/player/VideoPlayer";
import { cutMarkers } from "../lib/player";
import { canMove, durationOf, editsPayload, timeOf, wordOf, type Edge, type Edits } from "./reviewEdit";

const DOT = { green: "bg-ok", yellow: "bg-warn", red: "bg-bad" } as const;

export function Review() {
  const { currentDir, projects, metrics, review, preview, submitting, pausedForReview } = useApp();
  const p = projects.find((x) => x.dir === currentDir) ?? null;
  const m = currentDir ? metrics[currentDir] ?? null : null;
  const [moreOpen, setMoreOpen] = useState(false);
  const [dropKeeps, setDropKeeps] = useState<Set<string>>(new Set());
  const [dropShorts, setDropShorts] = useState<Set<string>>(new Set());
  const [onlyFlagged, setOnlyFlagged] = useState(false);
  const [edits, setEdits] = useState<Edits>({});
  const [titles, setTitles] = useState<Record<string, string>>({});
  const [src, setSrc] = useState<string | null>(null);
  const [selKind, setSelKind] = useState<"short" | "keep">("keep");

  useEffect(() => {
    if (currentDir) void actions.send({ type: "get_review", project_dir: currentDir } as never);
  }, [currentDir]);
  useEffect(() => {                                   // a fresh review_data = the engine's saved state: restart local edits from it
    setDropKeeps(new Set(review?.drop_keeps ?? []));
    setDropShorts(new Set(review?.drop_shorts ?? []));
    setEdits({});
    setTitles({});
  }, [review]);
  useEffect(() => {
    if (!preview) return setSrc(null);
    void engine.fileUrl(preview.path).then(setSrc).catch(() => setSrc(null));
  }, [preview]);

  const all = useMemo(() => review?.keeps ?? [], [review]);
  const keeps = useMemo(() => all.filter((k) => !onlyFlagged || k.confidence !== "green"), [all, onlyFlagged]);
  const [selKeep, setSelKeep] = useState<string | null>(null);
  const move = (id: string, e: Edge, w: number) => {
    setEdits((cur) => ({ ...cur, [id]: { ...cur[id], [e]: w } }));
    const k = all.find((x) => x.id === id);
    if (k && selKeep === id) {                          // the player follows the nudge: same keep, new boundary
      const a = e === "start" ? timeOf(k, "start", w) : timeOf(k, "start", wordOf(k, "start", edits));
      const b = e === "end" ? timeOf(k, "end", w) : timeOf(k, "end", wordOf(k, "end", edits));
      if (a !== null && b !== null && b > a) { setSelKind("keep"); actions.preview(a, b); }
    }
  };
  const sameSet = (a: Set<string>, b: string[]) => a.size === b.length && b.every((x) => a.has(x));
  const titleChanged = (id: string, orig: string) => titles[id] !== undefined && titles[id]!.trim() !== orig;
  const totalSec = all.filter((k) => !dropKeeps.has(k.id)).reduce((t, k) => t + (durationOf(k, edits) ?? k.end_sec - k.start_sec), 0);
  const toggle = (set: Set<string>, id: string, fn: (s: Set<string>) => void) => { const n = new Set(set); n.has(id) ? n.delete(id) : n.add(id); fn(n); };
  const dirty = !!review && (!sameSet(dropKeeps, review.drop_keeps) || !sameSet(dropShorts, review.drop_shorts) || Object.keys(edits).length > 0
    || review.shorts.some((s) => titleChanged(s.id, s.title_he)));
  const submit = () => {
    const shortTitles = Object.fromEntries((review?.shorts ?? []).map((s) => [s.id, (titles[s.id] ?? s.title_he).trim() || s.title_he]));
    void actions.submitReview([...dropKeeps], [...dropShorts], editsPayload(all, edits), shortTitles);
  };
  const play = (a: number, b: number, kind: "short" | "keep" = "keep") => { setSelKind(kind); if (kind === "short") setSelKeep(null); actions.preview(a, b); };
  const fromRow = (e: React.MouseEvent, fn: () => void) => { if (!(e.target as HTMLElement).closest("button,input,select,label,a")) fn(); };      // a click anywhere on the card plays it
  const clipCues = useMemo(() => (preview ? (review?.cues ?? []).map((c) => ({ ...c, start: c.start - preview.src_in, end: c.end - preview.src_in })) : []), [review, preview]);
  const clipMarkers = useMemo(() => (preview ? cutMarkers(all.filter((k) => !dropKeeps.has(k.id)).map((k) => ({ start: k.start_sec, end: k.end_sec })), preview.src_in, preview.src_out) : []),
    [all, dropKeeps, preview]);
  const allDropped = !!review && review.keeps.length > 0 && review.keeps.every((k) => dropKeeps.has(k.id));
  const strip = m ? metricStrip(m) : null;

  return (
    <div className="mx-auto max-w-6xl space-y-5 p-6">
      <header className="flex items-center justify-between">
        <h1 className="text-2xl font-bold">בדיקה: <Bidi>{p?.display_name ?? ""}</Bidi></h1>
        <div className="flex gap-2">
          {p && p.stage === "done" && p.outputs.some((o) => o.kind === "master") && <Button variant="ghost" onClick={() => setMoreOpen(true)}>הפק שורטס נוספים</Button>}
          <Button variant="ghost" onClick={() => nav.go("hub")}>חזרה לפרויקטים</Button>
        </div>
      </header>
      {moreOpen && p && <MoreShortsPanel p={p} onClose={() => setMoreOpen(false)} />}

      {review?.warnings?.includes("W_AUDIO_SYNC_LOW") && <p role="alert" data-testid="sync-warning" className="rounded-[4px] border border-yellow-700 bg-yellow-950 p-3 text-sm text-yellow-200">⚠ {codeText("W_AUDIO_SYNC_LOW")}</p>}

      {strip && (
        <div data-testid="metric-strip" className="grid grid-cols-2 gap-3 md:grid-cols-4">
          {([["זמן שנחסך", strip.timeSaved, "time"], ["תוצרים", strip.counts, "counts"], ["בריאות הרף-קאט", strip.health, "health"], ["זמן ריצה", strip.runTime, "run"]] as const).map(([label, v, id]) => (
            <Card key={id}><div className="text-xs text-slate-400">{label}</div><div data-testid={`metric-${id}`} className="mt-1 text-lg font-semibold"><Bidi>{v}</Bidi></div></Card>
          ))}
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-[1fr,420px]">
        <div className="space-y-5">
          {review && review.shorts.length > 0 && (
            <Card className="space-y-3" data-testid="shorts">
              <h2 className="font-semibold">קליפים קצרים</h2>
              {review.shorts.map((s) => (
                <article key={s.id} onClick={(e) => fromRow(e, () => play(s.start_sec, s.end_sec, "short"))} className={`cursor-pointer rounded-[4px] border border-ink-700 p-3 ${dropShorts.has(s.id) ? "opacity-40" : ""}`}>
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex flex-1 items-center gap-2 font-medium"><Bidi mono>{s.id}</Bidi>
                      <input aria-label={`כותרת ${s.id}`} maxLength={80} className="flex-1 rounded border border-ink-700 bg-ink-900 px-2 py-1 text-sm" value={titles[s.id] ?? s.title_he}
                        placeholder="ללא כותרת" onChange={(e) => setTitles((t) => ({ ...t, [s.id]: e.target.value }))} /></div>
                    <Badge tone="info">ציון <Bidi>{s.virality}</Bidi></Badge>
                  </div>
                  <p data-testid={`rationale-${s.id}`} className="mt-1 text-sm text-slate-300">{s.rationale_line}</p>
                  <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-slate-400">
                    <Bidi mono>{formatClock(s.start_sec)} – {formatClock(s.end_sec)}</Bidi>
                    <Button variant="ghost" className="!px-2 !py-1" onClick={() => play(s.start_sec, s.end_sec, "short")}>תצוגה מקדימה</Button>
                    <label className="flex items-center gap-1"><input type="checkbox" aria-label={`לכלול ${s.id}`} checked={!dropShorts.has(s.id)} onChange={() => toggle(dropShorts, s.id, setDropShorts)} />לכלול</label>
                  </div>
                </article>
              ))}
              {p?.outputs.some((o) => o.kind === "shorts_rationale") && (
                <Button variant="ghost" onClick={() => { const o = p.outputs.find((x) => x.kind === "shorts_rationale")!; void actions.view(`${p.dir}/${o.path}`.replace(/\\/g, "/")); }}>נימוקים מלאים ומועמדים שנדחו</Button>
              )}
            </Card>
          )}

          <Card className="space-y-2" data-testid="keeps">
            <div className="flex items-center justify-between">
              <h2 className="font-semibold">קטעים שנשארו ({review?.keeps.length ?? 0}) · <span data-testid="total-dur"><Bidi mono>{totalSec.toFixed(1)}</Bidi> ש׳</span></h2>
              <label className="flex items-center gap-1 text-sm"><input type="checkbox" checked={onlyFlagged} onChange={(e) => setOnlyFlagged(e.target.checked)} />רק קטעים לבדיקה</label>
            </div>
            <ul className="max-h-96 space-y-1 overflow-auto">
              {keeps.map((k) => {
                const idx = all.indexOf(k);
                const dur = durationOf(k, edits);
                const sT = timeOf(k, "start", wordOf(k, "start", edits)) ?? k.start_sec;
                const eT = timeOf(k, "end", wordOf(k, "end", edits)) ?? k.end_sec;
                const nudge = (e: Edge, d: number, label: string) => {
                  const w = wordOf(k, e, edits) + d;
                  return <button type="button" aria-label={`${label} ${k.id}`} disabled={!canMove(all, idx, e, w, edits)} className="min-w-[2rem] rounded border border-ink-700 bg-ink-800 px-1.5 py-0.5 text-xs hover:bg-ink-700 disabled:opacity-30"
                    onClick={() => move(k.id, e, w)}><Bidi mono>{d < 0 ? "−1" : "+1"}</Bidi></button>;
                };
                return (
                  <li key={k.id} onClick={(e) => fromRow(e, () => { setSelKeep(k.id); play(sT, eT); })} aria-current={selKeep === k.id ? "true" : undefined} className={`cursor-pointer space-y-1 rounded border-s-2 px-2 py-1 text-sm hover:bg-ink-800 ${selKeep === k.id ? "border-brand-400 bg-ink-800" : "border-transparent"} ${dropKeeps.has(k.id) ? "opacity-40" : ""}`}>
                    <div className="flex items-center gap-3">
                      <span role="img" aria-label={{ green: "ביטחון גבוה", yellow: "ביטחון בינוני", red: "ביטחון נמוך" }[k.confidence as "green" | "yellow" | "red"]} className={`h-2.5 w-2.5 rounded-full ${DOT[k.confidence as keyof typeof DOT]}`} />
                      <Bidi mono>{k.id}</Bidi>
                      <Bidi mono>{formatClock(sT)} – {formatClock(eT)}</Bidi>
                      <span data-testid={`dur-${k.id}`} className="text-xs text-slate-400">{dur === null ? "" : <><Bidi mono>{dur.toFixed(1)}</Bidi> ש׳</>}</span>
                      <span className="flex-1 truncate text-slate-400">{k.tags.map((t) => TAG_HE[t] ?? t).join(" · ")}</span>
                      <button className="text-brand-400 hover:underline" aria-label={`נגן ${k.id}`} onClick={() => { setSelKeep(k.id); play(sT, eT); }}>נגן</button>
                      <label className="flex items-center gap-1"><input type="checkbox" aria-label={`לכלול ${k.id}`} checked={!dropKeeps.has(k.id)} onChange={() => toggle(dropKeeps, k.id, setDropKeeps)} /></label>
                    </div>
                    <div className="flex flex-wrap items-center gap-2 pe-5 text-xs text-slate-400">
                      <span>התחלה:</span>{nudge("start", -1, "התחלה מילה אחורה")}{nudge("start", 1, "התחלה מילה קדימה")}
                      <span>סיום:</span>{nudge("end", -1, "סיום מילה אחורה")}{nudge("end", 1, "סיום מילה קדימה")}
                      {(["start", "end"] as const).map((e) => {
                        const alts = k.alternatives.filter((a) => a.edge === e);
                        return alts.length > 1 && (
                          <select key={e} aria-label={`חלופות ${e === "start" ? "התחלה" : "סיום"} ${k.id}`} className="rounded border border-ink-700 bg-ink-900 px-1 py-0.5"
                            value={wordOf(k, e, edits)} onChange={(ev) => move(k.id, e, Number(ev.target.value))}>
                            {alts.map((a) => <option key={a.w} value={a.w}>{formatClock(a.t)} · דמיון {Math.round(a.score)}{a.current ? " (ברירת מחדל)" : ""}</option>)}
                          </select>
                        );
                      })}
                    </div>
                  </li>
                );
              })}
            </ul>
          </Card>

          {review && (review.chapters.length > 0 || review.markers.length > 0) && (
            <Card className="grid gap-4 md:grid-cols-2">
              <div><h2 className="mb-1 font-semibold">פרקים</h2>
                <ul className="space-y-1 text-sm">{review.chapters.map((c, i) => <li key={i}><Bidi mono>{formatClock(c.at_sec)}</Bidi> {c.title_he}</li>)}</ul></div>
              <div><h2 className="mb-1 font-semibold">סמנים</h2>
                <ul className="space-y-1 text-sm">{review.markers.map((mk, i) => <li key={i}><Badge>{MARKER_HE[mk.category] ?? mk.category}</Badge> <Bidi mono>{formatClock(mk.at_sec)}</Bidi> {mk.note}</li>)}</ul></div>
            </Card>
          )}
        </div>

        <aside className="space-y-4">
          <Card className="space-y-2">
            <h2 className="font-semibold">נגן בדיקה (480p)</h2>
            {src && preview ? <VideoPlayer src={src} range={{ start: 0, end: preview.src_out - preview.src_in }} cues={clipCues} markers={clipMarkers} loopable={selKind === "short"} label="נגן בדיקה" />
              : <p className="text-sm text-slate-400">לחצו על קליפ או על קטע כדי לראות אותו כאן.</p>}
          </Card>
          <Card className="space-y-2">
            <h2 className="font-semibold">תוצרים</h2>
            <ul className="space-y-1 text-sm">
              {p?.outputs.filter((o) => o.kind !== "short").map((o) => (
                <li key={o.path} className="flex items-center justify-between gap-2">
                  <span>{OUTPUT_HE[o.kind] ?? o.name}</span>
                  <button className="text-brand-400 hover:underline" onClick={() => void actions.reveal(`${p.dir}/${o.path}`.replace(/\\/g, "/"))}>הצג בסייר</button>
                </li>
              ))}
            </ul>
          </Card>
          {review && review.unresolved_lines > 0 && <p className="text-sm text-yellow-200">⚠ {review.unresolved_lines} שורות בדוח לא הותאמו לתמלול. {codeText("W_ANCHORS_NEED_REVIEW")}</p>}
          {allDropped && <p role="alert" className="text-sm text-red-300">לא ניתן להסיר את כל הקטעים.</p>}
          <Button disabled={(!dirty && !pausedForReview) || submitting || allDropped} className="w-full" onClick={submit}>
            {pausedForReview ? "אישור וייצוא" : "החלת השינויים וייצוא מחדש"}
          </Button>
        </aside>
      </div>
      <ReadOnlyFileViewer />
    </div>
  );
}
