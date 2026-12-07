import { useEffect, useMemo, useState } from "react";

import { inProject, Thumb } from "../components/common/Thumb";
import { Badge, Bidi, Button, Card, Loading, Skeleton } from "../components/common/ui";
import { MoreShortsPanel } from "../components/hub/MoreShortsPanel";
import { ReadOnlyFileViewer } from "../components/hub/ReadOnlyFileViewer";
import { EpisodeTitles, IdeaList } from "../components/review/TitleIdeas";
import { EditSheet } from "../components/review/EditSheet";
import { NleTimeline } from "../components/review/NleTimeline";
import { VideoPlayer } from "../components/player/VideoPlayer";
import { codeText, formatClock, MARKER_HE, OUTPUT_HE, TAG_HE } from "../i18n/he";
import * as engine from "../engine";
import { cutMarkers, parseSrt, type Cue } from "../lib/player";
import { actions, nav, useApp } from "../stores/app";
import { metricStrip } from "../stores/metrics";
import type { ProjectSummary } from "../types/protocol";
import { canMove, durationOf, editsPayload, timeOf, wordOf, type Edge, type Edits } from "./reviewEdit";

const DOT = { green: "bg-ok", yellow: "bg-warn", red: "bg-bad" } as const;
const FULL = "__full__";

type StageSrc = { kind: "file"; path: string; srt: string | null; label: string } | { kind: "preview"; loop: boolean } | null;

/** A rendered output file (the clean master or `Shorts/Short_NN.mp4`) and its own .srt, if both exist. */
function fileOf(p: ProjectSummary | null, sel: string): { path: string; srt: string | null } | null {
  if (!p) return null;
  const video = sel === FULL ? p.outputs.find((o) => o.kind === "master") : p.outputs.find((o) => o.kind === "short" && o.name === `${sel}.mp4`);
  if (!video) return null;
  const srt = sel === FULL ? p.outputs.find((o) => o.kind === "srt_full") : p.outputs.find((o) => o.kind === "short" && o.name === `${sel}.srt`);
  return { path: inProject(p.dir, video.path), srt: srt ? inProject(p.dir, srt.path) : null };
}

/** A file on disk -> player URL + its SRT as cues (the player turns them into WebVTT for the CC toggle). */
function useFileMedia(path: string | null, srt: string | null): { src: string | null; cues: Cue[] } {
  const [src, setSrc] = useState<string | null>(null);
  const [cues, setCues] = useState<Cue[]>([]);
  useEffect(() => {
    let alive = true;
    setSrc(null);
    setCues([]);
    if (path) void engine.fileUrl(path).then((u) => alive && setSrc(u)).catch(() => undefined);
    if (path && srt) void engine.fileUrl(srt).then((u) => fetch(u)).then((r) => (r.ok ? r.text() : "")).then((t) => alive && setCues(parseSrt(t))).catch(() => undefined);
    return () => { alive = false; };
  }, [path, srt]);
  return { src, cues };
}

function DurationPill({ sec }: { sec: number }) {
  return <span className="absolute bottom-1.5 end-1.5 rounded bg-black/80 px-1.5 py-px text-[11px] font-medium text-slate-100"><Bidi mono>{formatClock(sec)}</Bidi></span>;
}

function PlaylistRow({ id, active, thumb, alt, sec, title, badge, dim, onClick }: {
  id: string; active: boolean; thumb: string | null; alt: string; sec: number; title: React.ReactNode; badge: React.ReactNode; dim?: boolean; onClick: () => void;
}) {
  return (
    <li>
      <button type="button" data-testid={`playlist-${id}`} aria-current={active ? "true" : undefined} onClick={onClick}
              className={`group flex w-full items-start gap-3 rounded-lg border-s-2 p-2 text-start ${active ? "border-brand-400 bg-ink-750 shadow-hair" : "border-transparent hover:bg-white/[0.04]"} ${dim ? "opacity-45" : ""}`}>
        <Thumb path={thumb} alt={alt} className="w-36 shrink-0 rounded-md"><DurationPill sec={sec} /></Thumb>
        <span className="min-w-0 flex-1 space-y-1.5 pt-0.5">
          <span className={`line-clamp-2 text-[13px] font-medium leading-snug ${active ? "text-slate-100" : "text-slate-200"}`}>{title}</span>
          <span className="flex flex-wrap items-center gap-1.5">{badge}</span>
        </span>
      </button>
    </li>
  );
}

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
  const [sel, setSel] = useState<string>(FULL);
  const [stage, setStage] = useState<StageSrc>(null);
  const [previewSrc, setPreviewSrc] = useState<string | null>(null);
  const [selKeep, setSelKeep] = useState<string | null>(null);
  const [clock, setClock] = useState<number | null>(null);          // player media time (clip-relative) while a source preview plays
  const [seekReq, setSeekReq] = useState<{ t: number; n: number } | null>(null);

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
    if (!preview) return setPreviewSrc(null);
    void engine.fileUrl(preview.path).then(setPreviewSrc).catch(() => setPreviewSrc(null));
  }, [preview]);

  const all = useMemo(() => review?.keeps ?? [], [review]);
  const keeps = useMemo(() => all.filter((k) => !onlyFlagged || k.confidence !== "green"), [all, onlyFlagged]);
  const shorts = review?.shorts ?? [];
  const short = sel === FULL ? null : shorts.find((s) => s.id === sel) ?? null;
  const outKey = p?.outputs.map((o) => `${o.path}:${o.mtime}:${o.size}`).join("|") ?? "";

  const playSource = (a: number, b: number, loop: boolean) => { setStage({ kind: "preview", loop }); actions.preview(a, b); };
  /** Choosing a playlist item: its rendered file when there is one (with its own subtitles), otherwise a 480p preview from the source. */
  const select = (id: string) => {
    setSel(id);
    setSelKeep(null);
    const f = fileOf(p, id);
    const s = shorts.find((x) => x.id === id);
    if (f) setStage({ kind: "file", ...f, label: id === FULL ? "הפודקאסט המלא" : id });
    else if (s) playSource(s.start_sec, s.end_sec, true);
    else setStage(null);
  };
  useEffect(() => {                                    // the pinned full episode plays on arrival, and again when its file appears
    if (sel !== FULL || (stage && stage.kind === "preview")) return;
    const f = fileOf(p, FULL);
    setStage(f ? { kind: "file", ...f, label: "הפודקאסט המלא" } : null);
  }, [currentDir, outKey]);                            // eslint-disable-line react-hooks/exhaustive-deps

  const file = useFileMedia(stage?.kind === "file" ? stage.path : null, stage?.kind === "file" ? stage.srt : null);

  const move = (id: string, e: Edge, w: number) => {
    setEdits((cur) => ({ ...cur, [id]: { ...cur[id], [e]: w } }));
    const k = all.find((x) => x.id === id);
    if (k && selKeep === id) {                          // the player follows the nudge: same keep, new boundary
      const a = e === "start" ? timeOf(k, "start", w) : timeOf(k, "start", wordOf(k, "start", edits));
      const b = e === "end" ? timeOf(k, "end", w) : timeOf(k, "end", wordOf(k, "end", edits));
      if (a !== null && b !== null && b > a) playSource(a, b, false);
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
  const fromRow = (e: React.MouseEvent, fn: () => void) => { if (!(e.target as HTMLElement).closest("button,input,select,label,a")) fn(); };      // a click anywhere on the row plays it
  const clipCues = useMemo(() => (preview ? (review?.cues ?? []).map((c) => ({ ...c, start: c.start - preview.src_in, end: c.end - preview.src_in })) : []), [review, preview]);
  const clipMarkers = useMemo(() => (preview ? cutMarkers(all.filter((k) => !dropKeeps.has(k.id)).map((k) => ({ start: k.start_sec, end: k.end_sec })), preview.src_in, preview.src_out) : []),
    [all, dropKeeps, preview]);
  const tlKeeps = useMemo(() => all.map((k) => ({
    id: k.id, dropped: dropKeeps.has(k.id), reason: k.tags.map((t) => TAG_HE[t] ?? t).join(" · ") || "ללא תיוג",
    start: timeOf(k, "start", wordOf(k, "start", edits)) ?? k.start_sec, end: timeOf(k, "end", wordOf(k, "end", edits)) ?? k.end_sec,
  })), [all, dropKeeps, edits]);
  const tlDuration = Math.max(review?.source_duration_sec ?? 0, ...all.map((k) => k.end_sec), 1);
  const seekSource = (t: number) => {                       // inside the playing clip: just seek; otherwise open a short source preview from there
    if (stage?.kind === "preview" && preview && t >= preview.src_in && t <= preview.src_out) setSeekReq({ t: t - preview.src_in, n: (seekReq?.n ?? 0) + 1 });
    else { setSelKeep(null); playSource(t, Math.min(tlDuration, t + 30), false); }
  };
  const playKeep = (id: string) => { const k = tlKeeps.find((x) => x.id === id); if (k) { setSelKeep(id); playSource(k.start, k.end, false); } };
  useEffect(() => { if (selKeep) document.querySelector(`[data-keep="${selKeep}"]`)?.scrollIntoView?.({ block: "nearest" }); }, [selKeep]);
  const allDropped = !!review && review.keeps.length > 0 && review.keeps.every((k) => dropKeeps.has(k.id));
  const strip = m ? metricStrip(m) : null;
  const canMore = !!p && p.stage === "done" && p.outputs.some((o) => o.kind === "master");
  const projectThumb = p?.thumbnail_path ? inProject(p.dir, p.thumbnail_path) : null;

  let player: React.ReactNode;
  if (stage?.kind === "file") {
    player = file.src ? <VideoPlayer src={file.src} cues={file.cues} label={stage.label} /> : <Skeleton className="aspect-video w-full !rounded-xl" testId="player-loading" />;
  } else if (stage?.kind === "preview") {
    player = previewSrc && preview
      ? <VideoPlayer src={previewSrc} range={{ start: 0, end: preview.src_out - preview.src_in }} cues={clipCues} markers={clipMarkers} loopable={stage.loop} label="נגן בדיקה" onClock={setClock} seekTo={seekReq} />
      : <Skeleton className="aspect-video w-full !rounded-xl" testId="player-loading" />;
  } else {
    player = (
      <div data-testid="player-empty" className="flex aspect-video w-full flex-col items-center justify-center gap-2 rounded-xl bg-ink-950 p-6 text-center shadow-elev-1">
        <p className="text-[14px] text-slate-300">{pausedForReview ? "הפודקאסט המלא ייווצר אחרי האישור." : "אין עדיין קובץ וידאו מלא."}</p>
        <p className="text-[12px] text-slate-500">בחרו שורט מהרשימה או קטע מתחת לנגן כדי לצפות בתצוגה מקדימה מהמקור.</p>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-[1500px] space-y-4 p-6">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-[22px] font-semibold">תוצאות: <Bidi>{p?.display_name ?? ""}</Bidi></h1>
        <div className="flex gap-2">
          {canMore && <Button variant="ghost" onClick={() => setMoreOpen(true)}>הפק שורטס נוספים</Button>}
          <Button variant="ghost" onClick={() => nav.go("hub")}>חזרה לפרויקטים</Button>
        </div>
      </header>
      {moreOpen && p && <MoreShortsPanel p={p} onClose={() => setMoreOpen(false)} />}
      {review?.warnings?.includes("W_AUDIO_SYNC_LOW") && <p role="alert" data-testid="sync-warning" className="rounded-lg bg-yellow-500/10 p-3 text-sm text-yellow-200 ring-1 ring-inset ring-yellow-400/20">⚠ {codeText("W_AUDIO_SYNC_LOW")}</p>}

      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_380px]">
        {/* ---------------------------------------------------------------- main stage */}
        <div className="min-w-0 space-y-4">
          <div data-testid="stage">{player}</div>

          {!review ? (
            <Loading label="טוען את תוצאות העריכה"><Card className="space-y-3"><Skeleton className="h-5 w-1/3" /><Skeleton lines={4} /></Card></Loading>
          ) : short ? (
            <Card className="space-y-3" data-testid="short-details">
              <div className="flex flex-wrap items-center gap-2">
                <Bidi mono>{short.id}</Bidi>
                <Badge tone="info">ציון <Bidi>{short.virality}</Bidi></Badge>
                <span className="text-[12px] text-slate-500"><Bidi mono>{formatClock(short.start_sec)} – {formatClock(short.end_sec)}</Bidi></span>
              </div>
              <input aria-label={`כותרת ${short.id}`} maxLength={80} value={titles[short.id] ?? short.title_he} placeholder="ללא כותרת" dir="auto"
                     onChange={(e) => setTitles((t) => ({ ...t, [short.id]: e.target.value }))}
                     className="w-full border-transparent bg-transparent px-2 py-1.5 text-[18px] font-semibold text-slate-100 hover:border-ink-700 focus:border-brand-400" />
              {(short.title_ideas ?? []).length > 0 && (
                <div className="space-y-1.5">
                  <div className="text-[12px] text-slate-400">רעיונות לכותרת (לחיצה מגדירה ככותרת השורט ומעתיקה)</div>
                  <IdeaList ideas={short.title_ideas ?? []} hint="הגדרה ככותרת השורט" testId={`ideas-${short.id}`} onPick={(t) => setTitles((x) => ({ ...x, [short.id]: t }))} />
                </div>
              )}
              <p data-testid={`rationale-${short.id}`} className="text-[13px] leading-relaxed text-slate-300">{short.rationale_line}</p>
              <div className="flex flex-wrap items-center gap-3 border-t border-white/[0.05] pt-3 text-[13px]">
                <label className="flex items-center gap-1.5"><input type="checkbox" aria-label={`לכלול ${short.id}`} checked={!dropShorts.has(short.id)} onChange={() => toggle(dropShorts, short.id, setDropShorts)} />לכלול בייצוא</label>
                <Button variant="ghost" onClick={() => playSource(short.start_sec, short.end_sec, true)}>תצוגה מקדימה מהמקור</Button>
              </div>
            </Card>
          ) : (
            <>
              {strip && (
                <div data-testid="metric-strip" className="grid grid-cols-2 gap-3 md:grid-cols-4">
                  {([["זמן שנחסך", strip.timeSaved, "time"], ["תוצרים", strip.counts, "counts"], ["בריאות הרף-קאט", strip.health, "health"], ["זמן ריצה", strip.runTime, "run"]] as const).map(([label, v, id]) => (
                    <Card key={id} className="!p-3"><div className="text-[11px] text-slate-500">{label}</div><div data-testid={`metric-${id}`} className="mt-1 text-[17px] font-semibold text-slate-100"><Bidi>{v}</Bidi></div></Card>
                  ))}
                </div>
              )}
              <Card>
                <NleTimeline duration={tlDuration} keeps={tlKeeps} selectedId={selKeep} playhead={stage?.kind === "preview" && preview && clock !== null ? preview.src_in + clock : null}
                             sponsors={review.sponsor_blocks.map((b) => ({ start: b.start_sec, end: b.end_sec }))}
                             shorts={shorts.map((x) => ({ id: x.id, start: x.start_sec, end: x.end_sec }))}
                             onSeek={seekSource} onSelect={playKeep} onPreview={playKeep} onToggle={(id) => toggle(dropKeeps, id, setDropKeeps)} />
              </Card>
              <Card className="space-y-2" data-testid="keeps">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 className="text-[15px] font-semibold">קטעים שנשארו ({review.keeps.length}) · <span data-testid="total-dur"><Bidi mono>{totalSec.toFixed(1)}</Bidi> ש׳</span></h2>
                  <label className="flex items-center gap-1.5 text-[13px]"><input type="checkbox" checked={onlyFlagged} onChange={(e) => setOnlyFlagged(e.target.checked)} />רק קטעים לבדיקה</label>
                </div>
                <ul className="max-h-[28rem] space-y-1 overflow-auto">
                  {keeps.map((k) => {
                    const idx = all.indexOf(k);
                    const dur = durationOf(k, edits);
                    const sT = timeOf(k, "start", wordOf(k, "start", edits)) ?? k.start_sec;
                    const eT = timeOf(k, "end", wordOf(k, "end", edits)) ?? k.end_sec;
                    const go = () => { setSelKeep(k.id); playSource(sT, eT, false); };
                    const nudge = (e: Edge, d: number, label: string) => {
                      const w = wordOf(k, e, edits) + d;
                      return <button type="button" aria-label={`${label} ${k.id}`} disabled={!canMove(all, idx, e, w, edits)} className="min-w-[2rem] rounded-md bg-ink-800 px-1.5 py-0.5 text-[12px] shadow-hair hover:bg-ink-750 disabled:opacity-30"
                        onClick={() => move(k.id, e, w)}><Bidi mono>{d < 0 ? "−1" : "+1"}</Bidi></button>;
                    };
                    return (
                      <li key={k.id} data-keep={k.id} onClick={(e) => fromRow(e, go)} aria-current={selKeep === k.id ? "true" : undefined}
                          className={`cursor-pointer space-y-1 rounded-md border-s-2 px-2.5 py-1.5 text-[13px] hover:bg-white/[0.04] ${selKeep === k.id ? "border-brand-400 bg-ink-800" : "border-transparent"} ${dropKeeps.has(k.id) ? "opacity-40" : ""}`}>
                        <div className="flex items-center gap-3">
                          <span role="img" aria-label={{ green: "ביטחון גבוה", yellow: "ביטחון בינוני", red: "ביטחון נמוך" }[k.confidence as "green" | "yellow" | "red"]} className={`h-2.5 w-2.5 rounded-full ${DOT[k.confidence as keyof typeof DOT]}`} />
                          <Bidi mono>{k.id}</Bidi>
                          <Bidi mono>{formatClock(sT)} – {formatClock(eT)}</Bidi>
                          <span data-testid={`dur-${k.id}`} className="text-[12px] text-slate-400">{dur === null ? "" : <><Bidi mono>{dur.toFixed(1)}</Bidi> ש׳</>}</span>
                          <span className="flex-1 truncate text-slate-400">{k.tags.map((t) => TAG_HE[t] ?? t).join(" · ")}</span>
                          <button className="text-brand-400 hover:underline" aria-label={`נגן ${k.id}`} onClick={go}>נגן</button>
                          <label className="flex items-center gap-1"><input type="checkbox" aria-label={`לכלול ${k.id}`} checked={!dropKeeps.has(k.id)} onChange={() => toggle(dropKeeps, k.id, setDropKeeps)} /></label>
                        </div>
                        <div className="flex flex-wrap items-center gap-2 pe-5 text-[12px] text-slate-400">
                          <span>התחלה:</span>{nudge("start", -1, "התחלה מילה אחורה")}{nudge("start", 1, "התחלה מילה קדימה")}
                          <span>סיום:</span>{nudge("end", -1, "סיום מילה אחורה")}{nudge("end", 1, "סיום מילה קדימה")}
                          {(["start", "end"] as const).map((e) => {
                            const alts = k.alternatives.filter((a) => a.edge === e);
                            return alts.length > 1 && (
                              <select key={e} aria-label={`חלופות ${e === "start" ? "התחלה" : "סיום"} ${k.id}`} className="px-1 py-0.5 text-[12px]"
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
              <EpisodeTitles ideas={review.episode_title_ideas ?? []} description={review.youtube_description ?? ""} />
              {review.edit_sheet && <EditSheet text={review.edit_sheet} />}
              {(review.chapters.length > 0 || review.markers.length > 0) && (
                <Card className="grid gap-4 md:grid-cols-2">
                  <div><h2 className="mb-1 text-[14px] font-semibold">פרקים</h2>
                    <ul className="space-y-1 text-[13px]">{review.chapters.map((c, i) => <li key={i}><Bidi mono>{formatClock(c.at_sec)}</Bidi> {c.title_he}</li>)}</ul></div>
                  <div><h2 className="mb-1 text-[14px] font-semibold">סמנים</h2>
                    <ul className="space-y-1 text-[13px]">{review.markers.map((mk, i) => <li key={i}><Badge>{MARKER_HE[mk.category] ?? mk.category}</Badge> <Bidi mono>{formatClock(mk.at_sec)}</Bidi> {mk.note}</li>)}</ul></div>
                </Card>
              )}
            </>
          )}

          <div data-testid="review-actions" className="surface flex flex-wrap items-center justify-between gap-3 p-4">
            <div className="min-w-0 space-y-1 text-[12px]">
              {review && review.unresolved_lines > 0 && <p className="text-yellow-200">⚠ {review.unresolved_lines} שורות בדוח לא הותאמו לתמלול. {codeText("W_ANCHORS_NEED_REVIEW")}</p>}
              {allDropped && <p role="alert" className="text-red-300">לא ניתן להסיר את כל הקטעים.</p>}
              {!allDropped && <p className="text-slate-500">{pausedForReview ? "בדקו את העריכה ואשרו כדי לייצא את הפודקאסט המלא ואת השורטס." : dirty ? "יש שינויים שלא יוצאו עדיין." : "הכול מיוצא ומעודכן."}</p>}
            </div>
            <div className="flex flex-wrap gap-2">
              {canMore && <Button variant="ghost" onClick={() => setMoreOpen(true)}>הפק שורטס נוספים</Button>}
              <Button glow={pausedForReview || dirty} disabled={(!dirty && !pausedForReview) || submitting || allDropped} onClick={submit}>
                {pausedForReview ? "אשר וייצא סופית" : "החלת השינויים וייצוא מחדש"}
              </Button>
            </div>
          </div>
        </div>

        {/* ---------------------------------------------------------------- playlist */}
        <aside data-testid="playlist" aria-label="רשימת ניגון" className="surface flex max-h-[calc(100vh-9rem)] flex-col lg:sticky lg:top-4">
          <header className="flex items-center justify-between border-b border-white/[0.05] px-4 py-2.5">
            <h2 className="text-[13px] font-semibold">רשימת ניגון</h2>
            <span className="text-[11px] text-slate-500"><Bidi>{shorts.length}</Bidi> שורטס</span>
          </header>
          {!review ? (
            <Loading label="טוען את רשימת הניגון">
              <ul className="space-y-2 p-2">{[0, 1, 2, 3].map((i) => <li key={i} className="flex gap-3 p-2"><Skeleton className="aspect-video w-36 shrink-0" /><div className="flex-1 space-y-2 pt-1"><Skeleton className="h-3" /><Skeleton className="h-3 w-2/3" /></div></li>)}</ul>
            </Loading>
          ) : (
            <ul className="space-y-0.5 overflow-auto p-2">
              <PlaylistRow id="full" active={sel === FULL} thumb={projectThumb} alt="הפודקאסט המלא" sec={totalSec} onClick={() => select(FULL)}
                           title="הפודקאסט המלא (ערוך)"
                           badge={<>{p?.outputs.some((o) => o.kind === "master") ? <Badge tone="ok">מוכן</Badge> : <Badge tone="warn">ממתין לאישור</Badge>}<Badge>{review.keeps.length} קטעים</Badge></>} />
              {shorts.length > 0 && <li className="px-2 pb-1 pt-3 text-[11px] font-medium text-slate-500">שורטס</li>}
              {shorts.map((s) => (
                <PlaylistRow key={s.id} id={s.id} active={sel === s.id} thumb={s.thumbnail_path && p ? inProject(p.dir, s.thumbnail_path) : null} alt={titles[s.id] ?? s.title_he}
                             sec={s.end_sec - s.start_sec} dim={dropShorts.has(s.id)} onClick={() => select(s.id)}
                             title={(titles[s.id] ?? s.title_he) || s.id}
                             badge={<><Badge tone={s.virality >= 80 ? "ok" : "info"}>ציון <Bidi>{s.virality}</Bidi></Badge>{fileOf(p, s.id) ? <Badge>מוכן</Badge> : null}{dropShorts.has(s.id) && <Badge tone="warn">לא ייוצא</Badge>}</>} />
              ))}
            </ul>
          )}
          {p && p.outputs.length > 0 && (
            <details className="border-t border-white/[0.05] px-4 py-2.5 text-[12px]">
              <summary className="cursor-pointer text-slate-400">קבצי תוצר</summary>
              <ul className="mt-2 space-y-1">
                {p.outputs.filter((o) => o.kind !== "short").map((o) => (
                  <li key={o.path} className="flex items-center justify-between gap-2">
                    <span>{OUTPUT_HE[o.kind] ?? o.name}</span>
                    <button className="text-brand-400 hover:underline" onClick={() => void actions.reveal(inProject(p.dir, o.path))}>הצג בסייר</button>
                  </li>
                ))}
                {p.outputs.some((o) => o.kind === "shorts_rationale") && (
                  <li><button className="text-brand-400 hover:underline" onClick={() => { const o = p.outputs.find((x) => x.kind === "shorts_rationale")!; void actions.view(inProject(p.dir, o.path)); }}>נימוקים מלאים ומועמדים שנדחו</button></li>
                )}
              </ul>
            </details>
          )}
        </aside>
      </div>
      <ReadOnlyFileViewer />
    </div>
  );
}
