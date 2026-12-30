import { useEffect, useMemo, useState } from "react";

import { inProject, Thumb } from "../components/common/Thumb";
import { WarnTip } from "../components/common/WarnTip";
import { Badge, Bidi, Button, Card, Loading, Modal, Skeleton } from "../components/common/ui";
import { MoreShortsPanel } from "../components/hub/MoreShortsPanel";
import { ReadOnlyFileViewer } from "../components/hub/ReadOnlyFileViewer";
import { EpisodeTitles, IdeaList } from "../components/review/TitleIdeas";
import { EditSheet } from "../components/review/EditSheet";
import { SeamNotes, TopicMap, type SeamNote } from "../components/review/TopicMap";
import { NleTimeline } from "../components/review/NleTimeline";
import { VideoPlayer } from "../components/player/VideoPlayer";
import { ARCHETYPE_HE, CATEGORY_HE, codeText, formatClock, MARKER_HE, OUTPUT_HE, REASON_HE, ROLE_HE, TAG_HE } from "../i18n/he";
import * as engine from "../engine";
import { cutMarkers, parseSrt, type Cue } from "../lib/player";
import { actions, nav, useApp } from "../stores/app";
import { metricStrip } from "../stores/metrics";
import type { ProjectSummary } from "../types/protocol";
import { canMove, durationOf, editsPayload, shortCoverage, timeOf, wordOf, type Edge, type Edits, type ReviewKeepT } from "./reviewEdit";

const DOT = { green: "bg-ok", yellow: "bg-warn", red: "bg-bad" } as const;
const FULL = "__full__";
const COVERAGE_HE = { partial: "חלק מהשורט הזה כבר לא נמצא בפרק המלא. השורט עצמו עדיין ייוצא כמו שהוא.", full: "כל הקטע של השורט הזה הוסר מהפרק המלא. השורט עצמו עדיין ייוצא כמו שהוא." } as const;

type Gap = { id: string; w_start: number; w_end: number; start_sec: number; end_sec: number; score?: number; category?: string; reason?: string };
type Teaser = { id: string; start_sec: number; end_sec: number; angle_he: string; quote_he: string };
type Opt = { w: number; t: number };
type ShortEdits = Record<string, { start?: number; end?: number }>;
type Row = { kind: "keep"; k: ReviewKeepT; n: number; t: number } | { kind: "gap"; g: Gap; n: number; t: number };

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
  const { currentDir, projects, metrics, review, preview, submitting, pausedForReview, lastError, outdatedCut } = useApp();
  const p = projects.find((x) => x.dir === currentDir) ?? null;
  const m = currentDir ? metrics[currentDir] ?? null : null;
  const exportIsFresh = p?.stage === "done";                                       // the engine reports "done" only while stages.export.status === "done"
  const staleExport = !!p && !exportIsFresh && (!!m || p.outputs.some((o) => o.kind === "master" || o.kind === "short"));      // files / numbers of an earlier cut
  const [moreOpen, setMoreOpen] = useState(false);
  const [dropKeeps, setDropKeeps] = useState<Set<string>>(new Set());
  const [dropShorts, setDropShorts] = useState<Set<string>>(new Set());
  const [onlyFlagged, setOnlyFlagged] = useState(false);
  const [edits, setEdits] = useState<Edits>({});
  const [titles, setTitles] = useState<Record<string, string>>({});
  const [restoreGaps, setRestoreGaps] = useState<Set<string>>(new Set());
  const [shortEdits, setShortEdits] = useState<ShortEdits>({});
  const [orderMode, setOrderMode] = useState<"chrono" | "ai">("chrono");
  const [order, setOrder] = useState<string[]>([]);
  const [editOpen, setEditOpen] = useState(false);                                // on a finished export the keeps panel hides behind a toggle
  const [titlesBusy, setTitlesBusy] = useState(false);
  useEffect(() => setTitlesBusy(false), [review, lastError]);                    // a refreshed review or an error ends the wait
  const [sel, setSel] = useState<string>(FULL);
  const [stage, setStage] = useState<StageSrc>(null);
  const [previewSrc, setPreviewSrc] = useState<string | null>(null);
  const [selKeep, setSelKeep] = useState<string | null>(null);
  const [clock, setClock] = useState<number | null>(null);          // player media time (clip-relative) while a source preview plays
  const [seekReq, setSeekReq] = useState<{ t: number; n: number } | null>(null);
  const [fileSeek, setFileSeek] = useState<{ t: number; n: number } | null>(null);       // only ever set by "play the full podcast from the start"

  useEffect(() => {
    if (currentDir) void actions.send({ type: "get_review", project_dir: currentDir } as never);
  }, [currentDir]);
  useEffect(() => {                                   // a fresh review_data = the engine's saved state: restart local edits from it
    setDropKeeps(new Set(review?.drop_keeps ?? []));
    setDropShorts(new Set(review?.drop_shorts ?? []));
    setEdits({});
    setTitles({});
    setRestoreGaps(new Set(review?.restore_gaps ?? []));
    setShortEdits((review?.short_edges ?? {}) as ShortEdits);
  }, [review]);
  const orderFromExport = exportIsFresh && !pausedForReview;
  useEffect(() => {                                   // the saved order wins; what the master was rendered with counts only while that master is current
    const saved = review?.order_ids ?? [];
    const ex = review?.exported as { order?: string } | null | undefined;          // what the current master was really rendered with
    const teaserIds = ((review?.teaser_options ?? []) as unknown as { id: string }[]).map((t) => t.id);
    setOrderMode(orderFromExport && (ex?.order === "ai" || ex?.order === "chrono") ? ex.order : saved.length ? "ai" : "chrono");
    setOrder(saved.length ? saved : (review?.suggested_order ?? []).filter((id) => !teaserIds.includes(id)));      // no teaser unless the editor picks one
  }, [review, orderFromExport]);
  useEffect(() => {
    if (!preview) return setPreviewSrc(null);
    void engine.fileUrl(preview.path).then(setPreviewSrc).catch(() => setPreviewSrc(null));
  }, [preview]);

  const all = useMemo(() => review?.keeps ?? [], [review]);
  const gaps = useMemo(() => (review?.gaps ?? []) as unknown as Gap[], [review]);
  const suggested = review?.suggested_order ?? [];
  const chronIds = useMemo(() => all.map((k) => k.id), [all]);
  const teasers = useMemo(() => (review?.teaser_options ?? []) as unknown as Teaser[], [review]);
  const tIds = useMemo(() => teasers.map((t) => t.id), [teasers]);
  const normOrder = useMemo(() => [...order.filter((id) => chronIds.includes(id) || tIds.includes(id)), ...chronIds.filter((id) => !order.includes(id))], [order, chronIds, tIds]);
  const teaserId = tIds.includes(normOrder[0] ?? "") ? normOrder[0]! : null;
  const pickTeaser = (id: string | null) => setOrder([...(id ? [id] : []), ...normOrder.filter((x) => !tIds.includes(x))]);
  const roleOf = (id: string) => ((review?.reordered_blocks ?? []) as unknown as { block_id: string; role: string }[]).find((b) => b.block_id === id)?.role;
  const aiKeepIds = useMemo(() => normOrder.filter((id) => !tIds.includes(id)), [normOrder, tIds]);
  const rows = useMemo<Row[]>(() => {
    const byId = new Map(all.map((k) => [k.id, k]));
    const restoredAfter = (id: string | null) => gaps.filter((g) => restoreGaps.has(g.id) && (all.filter((k) => k.w_start < g.w_start).at(-1)?.id ?? null) === id)      // the engine places them the same way
      .map((g) => ({ kind: "gap" as const, g, t: g.start_sec }));
    const base: Omit<Row, "n">[] = orderMode === "ai"
      ? [...restoredAfter(null), ...aiKeepIds.flatMap((id) => { const k = byId.get(id); return k ? [{ kind: "keep" as const, k, t: k.start_sec }, ...restoredAfter(id)] : []; })]
      : [...all.map((k) => ({ kind: "keep" as const, k, t: k.start_sec })), ...gaps.map((g) => ({ kind: "gap" as const, g, t: g.start_sec }))].sort((a, b) => a.t - b.t);
    return (base.map((r, i) => ({ ...r, n: i + 1 })) as Row[]).filter((r) => !onlyFlagged || (r.kind === "keep" && r.k.confidence !== "green"));
  }, [all, gaps, orderMode, aiKeepIds, onlyFlagged, restoreGaps]);
  const playFull = () => {                                                    // the rendered master from 0:00, or a source preview while it is not exported yet
    if (fileOf(p, FULL)) { select(FULL); setFileSeek({ t: 0, n: (fileSeek?.n ?? 0) + 1 }); }
    else { setSel(FULL); setSelKeep(null); playSource(0, Math.min(tlDuration, 120), false); }
  };
  const snippetAt = (t: number) => cueTextAt(t).split(/\s+/).filter(Boolean).slice(0, 10).join(" ");
  const cueTextAt = (t: number) => (review?.cues ?? []).find((c) => c.start <= t + 0.01 && c.end > t)?.text ?? "";
  const moveBlock = (id: string, d: -1 | 1) => setOrder(() => {
    const cur = [...aiKeepIds];                                                // the teaser always stays first
    const i = cur.indexOf(id);
    const j = i + d;
    if (i < 0 || j < 0 || j >= cur.length) return normOrder;
    [cur[i], cur[j]] = [cur[j]!, cur[i]!];
    return teaserId ? [teaserId, ...cur] : cur;
  });
  const chooseOrder = (m: "chrono" | "ai") => { setOrderMode(m); if (m === "ai" && !order.length) setOrder((suggested.length ? suggested : chronIds).filter((id) => !tIds.includes(id))); };
  const orderPayload = orderMode === "ai" ? normOrder : [];
  const shorts = review?.shorts ?? [];
  const uncovered = useMemo(() => Object.fromEntries((review?.shorts ?? []).filter((s) => !dropShorts.has(s.id))      // live: recomputed from the edits on screen
    .map((s) => [s.id, shortCoverage(s, all, dropKeeps, edits, gaps, restoreGaps, shortEdits).state])), [review, all, dropShorts, dropKeeps, edits, gaps, restoreGaps, shortEdits]);
  const coverageTip = (id: string, focusable: boolean) => {
    const state = uncovered[id];
    return state === "partial" || state === "full" ? <WarnTip text={COVERAGE_HE[state]} focusable={focusable} testId={`${focusable ? "coverage-detail" : "coverage"}-${id}`} /> : null;
  };
  const topics = review?.topic_map ?? [];
  const seamNotes = (review?.seam_notes ?? []) as unknown as SeamNote[];
  const shortWord = (s: (typeof shorts)[number], side: Edge) => shortEdits[s.id]?.[side] ?? (side === "start" ? s.w_start : s.w_end);
  const shortTime = (s: (typeof shorts)[number], side: Edge) => (((side === "start" ? s.start_opts : s.end_opts) ?? []) as unknown as Opt[]).find((o) => o.w === shortWord(s, side))?.t ?? (side === "start" ? s.start_sec : s.end_sec);
  /** What really plays: the engine's figure (cut fillers, pauses and removed stretches do not count) plus the edges moved on screen. */
  const shortSec = (s: (typeof shorts)[number]) => Math.max(0, (s.play_sec || s.end_sec - s.start_sec) + (s.segments?.length ? 0 : shortTime(s, "end") - s.end_sec - (shortTime(s, "start") - s.start_sec)));
  /** The offered word nearest to one second earlier/later than the current edge (null when none, or when the Short would drop under 3 s). */
  const trimTo = (s: (typeof shorts)[number], side: Edge, dir: -1 | 1): Opt | null => {
    const cur = shortTime(s, side);
    const pool = (((side === "start" ? s.start_opts : s.end_opts) ?? []) as unknown as Opt[]).filter((o) => (dir < 0 ? o.t < cur - 0.05 : o.t > cur + 0.05));
    const best = pool.sort((a, b) => Math.abs(a.t - (cur + dir)) - Math.abs(b.t - (cur + dir)))[0] ?? null;
    if (!best) return null;
    const a = side === "start" ? best.t : shortTime(s, "start");
    const b = side === "end" ? best.t : shortTime(s, "end");
    return b - a >= 3 ? best : null;
  };
  const trimShort = (s: (typeof shorts)[number], side: Edge, dir: -1 | 1) => {
    const o = trimTo(s, side, dir);
    if (!o) return;
    setShortEdits((cur) => ({ ...cur, [s.id]: { ...cur[s.id], [side]: o.w } }));
    if (stage?.kind === "preview") playSource(side === "start" ? o.t : shortTime(s, "start"), side === "end" ? o.t : shortTime(s, "end"), true);
  };
  const short = sel === FULL ? null : shorts.find((s) => s.id === sel) ?? null;
  const outKey = p?.outputs.map((o) => `${o.path}:${o.mtime}:${o.size}`).join("|") ?? "";

  const playSource = (a: number, b: number, loop: boolean) => { setStage({ kind: "preview", loop }); actions.preview(a, b); };
  /** Choosing a playlist item: its rendered file when there is one (with its own subtitles), otherwise a 480p preview from the source. */
  const select = (id: string) => {
    setSel(id);
    setFileSeek(null);
    setSelKeep(null);
    const f = id === FULL || exportIsFresh ? fileOf(p, id) : null;                // a stale Short_NN.mp4 belongs to another cut: play the source
    const s = shorts.find((x) => x.id === id);
    if (f) setStage({ kind: "file", ...f, label: id === FULL ? "הפודקאסט המלא" : id });
    else if (s?.segments?.length) playSource(s.segments[0]!.start, s.segments[0]!.end, false);      // a stitched Short has no single source range: its opening piece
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
  const totalSec = all.filter((k) => !dropKeeps.has(k.id)).reduce((t, k) => t + (durationOf(k, edits) ?? k.end_sec - k.start_sec), 0)
    + gaps.filter((g) => restoreGaps.has(g.id)).reduce((t, g) => t + (g.end_sec - g.start_sec), 0);
  const toggle = (set: Set<string>, id: string, fn: (s: Set<string>) => void) => { const n = new Set(set); n.has(id) ? n.delete(id) : n.add(id); fn(n); };
  const dirty = !!review && (!sameSet(dropKeeps, review.drop_keeps) || !sameSet(dropShorts, review.drop_shorts) || Object.keys(edits).length > 0
    || review.shorts.some((s) => titleChanged(s.id, s.title_he))
    || !sameSet(restoreGaps, review.restore_gaps ?? []) || JSON.stringify(shortEdits) !== JSON.stringify(review.short_edges ?? {})
    || orderPayload.join() !== (review.order_ids ?? []).join());
  const submit = () => {
    const shortTitles = Object.fromEntries((review?.shorts ?? []).map((s) => [s.id, (titles[s.id] ?? s.title_he).trim() || s.title_he]));
    void actions.submitReview([...dropKeeps], [...dropShorts], editsPayload(all, edits), shortTitles, { restore_gaps: [...restoreGaps], short_edges: shortEdits, order_ids: orderPayload });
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
  const allDropped = !!review && review.keeps.length > 0 && review.keeps.every((k) => dropKeeps.has(k.id)) && restoreGaps.size === 0;
  const strip = m && exportIsFresh ? metricStrip(m) : null;
  const canMore = !!p && p.stage === "done" && p.outputs.some((o) => o.kind === "master");
  const exportedView = !!p && !pausedForReview && p.outputs.some((o) => o.kind === "master");                    // the finished Results view
  const exportedInfo = (review?.exported ?? null) as { order: string; teaser: string | null } | null;
  const activeKeeps = (orderMode === "ai"
    ? normOrder.map((id) => all.find((k) => k.id === id)).filter((k): k is ReviewKeepT => !!k)
    : all).filter((k) => !dropKeeps.has(k.id));
  let uncutPauseSec = 0;
  for (let i = 1; i < activeKeeps.length; i++) {
    const prev = activeKeeps[i - 1]!;
    const cur = activeKeeps[i]!;
    if (wordOf(cur, "start", edits) === wordOf(prev, "end", edits) + 1) {
      const prevEnd = timeOf(prev, "end", wordOf(prev, "end", edits)) ?? prev.end_sec;
      const curStart = timeOf(cur, "start", wordOf(cur, "start", edits)) ?? cur.start_sec;
      uncutPauseSec += Math.max(0, curStart - prevEnd);
    }
  }
  const activeTeaser = orderMode === "ai" && teaserId ? teasers.find((t) => t.id === teaserId) ?? null : null;
  const activeTeaserSec = activeTeaser ? Math.max(0, activeTeaser.end_sec - activeTeaser.start_sec) : 0;
  const fullSec = !dirty && exportedView && exportIsFresh && m ? m.clean_duration_sec : totalSec + uncutPauseSec + activeTeaserSec;
  const projectThumb = p?.thumbnail_path ? inProject(p.dir, p.thumbnail_path) : null;

  const cutReady = review?.cut_ready !== false;                                   // false = the last AI run did not finish: these decisions cannot be exported
  const needsExport = pausedForReview || dirty || staleExport;
  const exportButton = (glow: boolean) => (                                       // rendered twice: header end + bottom bar (the glow stays at the bottom only)
    <Button glow={glow && cutReady && needsExport} disabled={!review || !cutReady || !needsExport || submitting || allDropped} onClick={submit}>
      {pausedForReview ? "אשר וייצא סופית" : "החלת השינויים וייצוא מחדש"}
    </Button>
  );

  let player: React.ReactNode;
  if (stage?.kind === "file") {
    player = file.src ? <VideoPlayer src={file.src} cues={file.cues} label={stage.label} seekTo={fileSeek} /> : <Skeleton className="aspect-video w-full !rounded-xl" testId="player-loading" />;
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
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-[22px] font-semibold">תוצאות: <Bidi>{p?.display_name ?? ""}</Bidi></h1>
          {exportedView && exportedInfo && (
            <Badge tone="info" testId="exported-badge">
              גרסה מיוצאת: {exportedInfo.order === "ai" ? "הצעת סדר של ה-AI" : "סדר כרונולוגי"} · {exportedInfo.teaser ? <>טיזר <Bidi mono>{exportedInfo.teaser}</Bidi></> : "ללא טיזר"}
            </Badge>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          {review && !submitting && <Button variant="ghost" onClick={() => void actions.rerunDecide()}>הרץ מחדש החלטות AI</Button>}
          {canMore && <Button variant="ghost" onClick={() => setMoreOpen(true)}>הפק שורטס נוספים</Button>}
          <Button variant="ghost" onClick={() => nav.go("hub")}>חזרה לפרויקטים</Button>
          {exportButton(false)}
        </div>
      </header>
      {(staleExport || !cutReady) && <p role="status" dir="rtl" data-testid="stale-export" className="rounded-lg bg-yellow-500/10 p-3 text-sm text-yellow-200 ring-1 ring-inset ring-yellow-400/20">{cutReady ? "גרסה קודמת — יש לייצא מחדש כדי לראות את התוצאה העדכנית" : "הרצת ה-AI האחרונה לא הושלמה — יש ללחוץ על «הרץ מחדש החלטות AI» לפני הייצוא"}</p>}
      {outdatedCut && outdatedCut.dir === currentDir && (
        <Modal title="החיתוך הזה כבר לא מעודכן" onClose={actions.dismissOutdatedCut}>
          <div dir="rtl" data-testid="outdated-cut" className="space-y-3 text-[13px]">
            <p>{outdatedCut.canAccept ? "ההגדרות, התמלול או מדריכי הערוץ השתנו מאז שהחיתוך נוצר." : outdatedCut.reason === "not_ready" ? "התמלול או הרצת ה-AI האחרונה לא הושלמו, ולכן אי אפשר לייצא את החיתוך." : "סרטון המקור השתנה מאז שהחיתוך נוצר, ולכן אי אפשר לייצא אותו."} העריכות שלך נשמרו ושום דבר לא הופעל.</p>
            <p className="text-slate-400">הרצה מחדש של ה-AI יוצרת חיתוך חדש, והעריכות הנוכחיות לא יחולו עליו.</p>
            <div className="flex flex-wrap gap-2">
              {outdatedCut.canAccept && <Button onClick={() => void actions.exportReviewed(true)}>ייצא את החיתוך כמו שהוא</Button>}
              <Button variant="ghost" onClick={() => void actions.rerunDecide()}>הרץ מחדש החלטות AI</Button>
            </div>
          </div>
        </Modal>
      )}
      {moreOpen && p && <MoreShortsPanel p={p} onClose={() => setMoreOpen(false)} />}
      {canMore && review && !(review.episode_title_ideas?.length || review.youtube_description || review.shorts.some((s) => (s.title_ideas ?? []).length)) && (
        <div data-testid="titles-missing" className="flex flex-wrap items-center justify-between gap-3 rounded-lg bg-brand-500/10 p-3 text-sm text-slate-200 ring-1 ring-inset ring-brand-400/20">
          <span>אין עדיין רעיונות לכותרות לפרק ולשורטס. אפשר לייצר אותם עכשיו מהחיתוך הקיים, בלי לחתוך מחדש.</span>
          <Button variant="ghost" disabled={titlesBusy || !currentDir} onClick={() => { if (!currentDir) return; setTitlesBusy(true); void actions.send({ type: "generate_titles", project_dir: currentDir } as never); }}>
            {titlesBusy ? "מייצר כותרות…" : "צור כותרות"}
          </Button>
        </div>
      )}
      {(review?.warnings ?? []).filter((w) => w === "W_IDEAS_QUOTA" || w === "W_IDEAS_SKIPPED").map((w) => (
        <p key={w} role="alert" data-testid="ideas-warning" className="rounded-lg bg-yellow-500/10 p-3 text-sm text-yellow-200 ring-1 ring-inset ring-yellow-400/20">⚠ {codeText(w)}</p>
      ))}
      {canMore && review?.ideas_stale && (
        <div data-testid="ideas-stale" className="flex flex-wrap items-center justify-between gap-3 rounded-lg bg-brand-500/10 p-3 text-sm text-slate-200 ring-1 ring-inset ring-brand-400/20">
          <span>מדריך הסגנון או הדירוגים התעדכנו אחרי שנוצרו הכותרות. החיתוך נשמר כמו שהוא: אפשר לרענן רק את הכותרות.</span>
          <Button variant="ghost" disabled={titlesBusy || !currentDir} onClick={() => { if (!currentDir) return; setTitlesBusy(true); void actions.send({ type: "generate_titles", project_dir: currentDir } as never); }}>
            {titlesBusy ? "מרענן כותרות…" : "רענן כותרות"}
          </Button>
        </div>
      )}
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
                {coverageTip(short.id, true)}
                {short.archetype && <Badge tone="info">{ARCHETYPE_HE[short.archetype] ?? short.archetype}</Badge>}
                <span data-testid={`short-range-${short.id}`} className="text-[12px] text-slate-500">{short.segments?.length ? <><Bidi>{short.segments.length}</Bidi> קטעים, <Bidi mono>{formatClock(short.play_sec ?? 0)}</Bidi></> : <Bidi mono>{formatClock(shortTime(short, "start"))} – {formatClock(shortTime(short, "end"))}</Bidi>}</span>
              </div>
              {short.hook_quote_he && <p data-testid={`hook-${short.id}`} dir="auto" className="text-[14px] font-bold leading-snug text-slate-100">״{short.hook_quote_he}״</p>}
              {short.segments?.length ? (
                <ol data-testid={`segments-${short.id}`} className="space-y-1 text-[13px]">
                  {short.segments.map((g, i) => (
                    <li key={i} className="flex flex-wrap items-center gap-2">
                      <Bidi mono>{i + 1}</Bidi><Badge>{ROLE_HE[g.role] ?? g.role}</Badge><Bidi mono>{formatClock(g.start)}–{formatClock(g.end)}</Bidi>
                      <button type="button" aria-label={`נגן קטע ${i + 1} ${short.id}`} onClick={() => playSource(g.start, g.end, false)} className="rounded-md bg-ink-800 px-2 py-0.5 text-[12px] shadow-hair hover:bg-ink-750">נגן</button>
                    </li>
                  ))}
                </ol>
              ) : <div className="flex flex-wrap items-center gap-2 text-[12px] text-slate-400">
                {(["start", "end"] as const).map((side) => (
                  <span key={side} className="flex items-center gap-1.5">
                    <span>{side === "start" ? "התחלה:" : "סיום:"}</span>
                    {([-1, 1] as const).map((d) => (
                      <button key={d} type="button" aria-label={`${side === "start" ? "התחלה" : "סיום"} ${d < 0 ? "שנייה אחורה" : "שנייה קדימה"} ${short.id}`} disabled={!trimTo(short, side, d)}
                              onClick={() => trimShort(short, side, d)} className="min-w-[2.25rem] rounded-md bg-ink-800 px-1.5 py-0.5 text-[12px] shadow-hair hover:bg-ink-750 disabled:opacity-30">
                        <Bidi mono>{d < 0 ? "−1 ש׳" : "+1 ש׳"}</Bidi>
                      </button>
                    ))}
                  </span>
                ))}
              </div>}
              <SeamNotes notes={seamNotes.filter((n) => n.where === short.id)} />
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
                {!short.segments?.length && <Button variant="ghost" onClick={() => playSource(shortTime(short, "start"), shortTime(short, "end"), true)}>תצוגה מקדימה מהמקור</Button>}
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
                             shorts={shorts.flatMap((x) => (x.segments?.length ? x.segments.map((g, i) => ({ id: `${x.id} #${i + 1}`, start: g.start, end: g.end })) : [{ id: x.id, start: x.start_sec, end: x.end_sec }]))}
                             onSeek={seekSource} onSelect={playKeep} onPreview={playKeep} onToggle={(id) => toggle(dropKeeps, id, setDropKeeps)} />
              </Card>
              {topics.length > 0 && (
                <TopicMap topics={topics} gaps={gaps} picks={{ dropKeeps, restoreGaps }} warnings={review.warnings ?? []} notes={seamNotes.filter((n) => n.where === "episode")}
                          onChange={(n) => { setDropKeeps(n.dropKeeps); setRestoreGaps(n.restoreGaps); }} onPlay={(a, b) => playSource(a, b, false)} />
              )}
              {exportedView && <div><Button variant="ghost" aria-pressed={editOpen} onClick={() => setEditOpen((v) => !v)}>ערוך קטעים וייצא מחדש</Button></div>}
              {(!exportedView || editOpen) && <Card className="space-y-2" data-testid="keeps">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 className="text-[15px] font-semibold">קטעים שנשארו ({review.keeps.length}) · <span data-testid="total-dur"><Bidi mono>{totalSec.toFixed(1)}</Bidi> ש׳</span></h2>
                  <Button variant="ghost" onClick={playFull}>▶ נגן פודקאסט מלא מההתחלה</Button>
                  <label className="flex items-center gap-1.5 text-[13px]"><input type="checkbox" checked={onlyFlagged} onChange={(e) => setOnlyFlagged(e.target.checked)} />רק קטעים לבדיקה</label>
                </div>
                <div role="radiogroup" aria-label="סדר הקטעים" className="flex flex-wrap items-center gap-4 text-[13px]">
                  <label className="flex items-center gap-1.5"><input type="radio" name="block-order" checked={orderMode === "chrono"} onChange={() => chooseOrder("chrono")} />סדר כרונולוגי</label>
                  <label className="flex items-center gap-1.5"><input type="radio" name="block-order" checked={orderMode === "ai"} onChange={() => chooseOrder("ai")} />הצעת סדר של ה-AI</label>
                  {orderMode === "ai" && teasers.length > 0 && (
                    <div role="radiogroup" aria-label="טיזר פתיחה" data-testid="teaser-options" className="flex w-full flex-wrap gap-2 pt-1">
                      {teasers.map((t) => (
                        <label key={t.id} className={`flex max-w-[22rem] cursor-pointer flex-col gap-0.5 rounded-lg px-2.5 py-1.5 text-[12px] ring-1 ring-inset ${teaserId === t.id ? "bg-brand-500/15 ring-brand-400/40" : "bg-ink-800 ring-white/[0.06]"}`}>
                          <span className="flex items-center gap-1.5"><input type="radio" name="teaser" checked={teaserId === t.id} onChange={() => pickTeaser(t.id)} />
                            <b>{t.angle_he || t.id}</b><span className="text-slate-400"><Bidi mono>{Math.round(t.end_sec - t.start_sec)}</Bidi> ש׳</span></span>
                          <span data-testid={`teaser-time-${t.id}`} className="text-slate-400">מ-<Bidi mono>{formatClock(t.start_sec)}</Bidi> – <Bidi mono>{formatClock(t.end_sec)}</Bidi></span>
                          <button type="button" aria-label={`נגן טיזר ${t.id}`} className="self-start text-brand-400 hover:underline"
                                  onClick={(e) => { e.preventDefault(); setSelKeep(null); playSource(t.start_sec, t.end_sec, false); }}>▶ נגן טיזר</button>
                          {t.quote_he && <span className="truncate text-slate-400" dir="auto">״{t.quote_he}״</span>}
                        </label>
                      ))}
                      <label className="flex items-center gap-1.5 rounded-lg bg-ink-800 px-2.5 py-1.5 text-[12px] ring-1 ring-inset ring-white/[0.06]"><input type="radio" name="teaser" checked={teaserId === null} onChange={() => pickTeaser(null)} />ללא טיזר</label>
                    </div>
                  )}
                  {orderMode === "ai" && !suggested.length && <span className="text-[12px] text-slate-500">ה-AI לא הציע שינוי סדר: אפשר לסדר ידנית עם החיצים.</span>}
                </div>
                <ul className="max-h-[28rem] space-y-1 overflow-auto">
                  {orderMode === "ai" && teaserId && (() => {
                    const t = teasers.find((x) => x.id === teaserId)!;
                    return (
                      <li data-testid="teaser-row" className="flex items-center gap-3 rounded-md border-s-2 border-brand-400 bg-brand-500/10 px-2.5 py-1.5 text-[13px]">
                        <span className="w-6 text-end text-[12px] text-slate-500"><Bidi mono>0</Bidi></span>
                        <b>פתיח טיזר · <Bidi mono>{t.id}</Bidi></b>
                        <Bidi mono>{formatClock(t.start_sec)} – {formatClock(t.end_sec)}</Bidi>
                        <span className="flex-1 truncate text-slate-400" dir="auto">{t.quote_he}</span>
                        <button className="text-brand-400 hover:underline" aria-label={`נגן טיזר ${t.id} מהרשימה`} onClick={() => { setSelKeep(null); playSource(t.start_sec, t.end_sec, false); }}>נגן</button>
                      </li>
                    );
                  })()}
                  {rows.map((row) => {
                    if (row.kind === "gap") {
                      const g = row.g;
                      const on = restoreGaps.has(g.id);
                      return (
                        <li key={g.id} data-gap={g.id} className={`space-y-1 rounded-md border-s-2 border-transparent px-2.5 py-1.5 text-[13px] hover:bg-white/[0.04] ${on ? "" : "opacity-60"}`}>
                          <div className="flex items-center gap-3">
                            <span className="w-6 text-end text-[12px] text-slate-500"><Bidi mono>{row.n}</Bidi></span>
                            <Bidi mono>{g.id}</Bidi>
                            <Bidi mono>{formatClock(g.start_sec)} – {formatClock(g.end_sec)}</Bidi>
                            <span className="text-[12px] text-slate-400"><Bidi mono>{(g.end_sec - g.start_sec).toFixed(1)}</Bidi> ש׳</span>
                            <span className="flex-1 truncate text-slate-500" dir="auto">{cueTextAt(g.start_sec)}</span>
                            {g.reason && REASON_HE[g.reason] ? <Badge>{REASON_HE[g.reason]}</Badge> : g.score ? <Badge>{g.score}/10 · {CATEGORY_HE[g.category ?? ""] ?? g.category}{on ? "" : " — הוסר"}</Badge> : !on && <Badge>הוסר</Badge>}
                            <button className="text-brand-400 hover:underline" aria-label={`נגן ${g.id}`} onClick={() => { setSelKeep(null); playSource(g.start_sec, g.end_sec, false); }}>נגן</button>
                            <label className="flex items-center gap-1"><input type="checkbox" aria-label={`לכלול ${g.id}`} checked={on} onChange={() => toggle(restoreGaps, g.id, setRestoreGaps)} /></label>
                          </div>
                        </li>
                      );
                    }
                    const k = row.k;
                    const idx = all.indexOf(k);
                    const at = aiKeepIds.indexOf(k.id);                        // place among the keeps: restored gaps take rows too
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
                          <span className="w-6 text-end text-[12px] text-slate-500"><Bidi mono>{row.n}</Bidi></span>
                          <Bidi mono>{k.id}</Bidi>
                          {roleOf(k.id) === "cold_open" && <Badge tone="info">פתיח</Badge>}
                          {k.needs_review ? <Badge tone="warn"><span data-testid={`review-${k.id}`}>{k.review_label}</span></Badge> : null}
                          {k.score ? <Badge tone={k.score >= 8 ? "ok" : "info"}><span data-testid={`score-${k.id}`}>{k.score}/10 · {CATEGORY_HE[k.category ?? ""] ?? k.category}</span></Badge> : null}
                          <Bidi mono>{formatClock(sT)} – {formatClock(eT)}</Bidi>
                          <span data-testid={`dur-${k.id}`} className="text-[12px] text-slate-400">{dur === null ? "" : <><Bidi mono>{dur.toFixed(1)}</Bidi> ש׳</>}</span>
                          <span data-testid={`snippet-${k.id}`} className="flex-1 truncate text-slate-400" dir="auto">{snippetAt(k.start_sec) || k.block_reason}{k.tags.length ? ` · ${k.tags.map((t) => TAG_HE[t] ?? t).join(" · ")}` : ""}</span>
                          {orderMode === "ai" && idx !== at && <Badge tone="warn">הוזז מ-<Bidi mono>{formatClock(k.start_sec)}</Bidi></Badge>}
                          <button className="text-brand-400 hover:underline" aria-label={`נגן ${k.id}`} onClick={go}>נגן</button>
                          <label className="flex items-center gap-1"><input type="checkbox" aria-label={`לכלול ${k.id}`} checked={!dropKeeps.has(k.id)} onChange={() => toggle(dropKeeps, k.id, setDropKeeps)} /></label>
                          {orderMode === "ai" && (
                            <span className="flex gap-0.5">
                              <button type="button" aria-label={`הזז למעלה ${k.id}`} disabled={at === 0} onClick={() => moveBlock(k.id, -1)} className="rounded bg-ink-800 px-1.5 text-[12px] disabled:opacity-30">↑</button>
                              <button type="button" aria-label={`הזז למטה ${k.id}`} disabled={at === aiKeepIds.length - 1} onClick={() => moveBlock(k.id, 1)} className="rounded bg-ink-800 px-1.5 text-[12px] disabled:opacity-30">↓</button>
                            </span>
                          )}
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
              </Card>}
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
              {!allDropped && <p className="text-slate-500">{pausedForReview ? "בדקו את העריכה ואשרו כדי לייצא את הפודקאסט המלא ואת השורטס." : dirty ? "יש שינויים שלא יוצאו עדיין." : exportIsFresh ? "הכול מיוצא ומעודכן." : null}</p>}
            </div>
            <div className="flex flex-wrap gap-2">
              {canMore && <Button variant="ghost" onClick={() => setMoreOpen(true)}>הפק שורטס נוספים</Button>}
              {exportButton(true)}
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
              <PlaylistRow id="full" active={sel === FULL} thumb={projectThumb} alt="הפודקאסט המלא" sec={fullSec} onClick={() => select(FULL)}
                           title="הפודקאסט המלא (ערוך)"
                           badge={<>{p?.outputs.some((o) => o.kind === "master") ? (exportIsFresh ? <Badge tone="ok">מוכן</Badge> : <Badge tone="warn">גרסה קודמת</Badge>) : <Badge tone="warn">ממתין לאישור</Badge>}<Badge>{review.keeps.length} קטעים</Badge></>} />
              {shorts.length > 0 && <li className="px-2 pb-1 pt-3 text-[11px] font-medium text-slate-500">שורטס</li>}
              {shorts.map((s) => (
                <PlaylistRow key={s.id} id={s.id} active={sel === s.id} thumb={s.thumbnail_path && p ? inProject(p.dir, s.thumbnail_path) : null} alt={titles[s.id] ?? s.title_he}
                             sec={shortSec(s)} dim={dropShorts.has(s.id)} onClick={() => select(s.id)}
                             title={(titles[s.id] ?? s.title_he) || s.id}
                             badge={<>{coverageTip(s.id, false)}<Badge tone={s.virality >= 80 ? "ok" : "info"}>ציון <Bidi>{s.virality}</Bidi></Badge>{exportIsFresh && fileOf(p, s.id) ? <Badge>מוכן</Badge> : null}{dropShorts.has(s.id) && <Badge tone="warn">לא ייוצא</Badge>}</>} />
              ))}
            </ul>
          )}
          {p && p.outputs.some((o) => o.kind === "master") && (
            <div className="border-t border-white/[0.05] px-4 py-2.5">
              <Button variant="ghost" onClick={() => void actions.openFolder(inProject(p.dir, p.outputs.find((o) => o.kind === "master")!.path)).catch(() => undefined)}>פתח תיקיית ייצוא</Button>
            </div>
          )}
          {p && p.outputs.length > 0 && (
            <details className="border-t border-white/[0.05] px-4 py-2.5 text-[12px]">
              <summary className="cursor-pointer text-slate-400">קבצי תוצר</summary>
              <ul className="mt-2 space-y-1">
                {p.outputs.filter((o) => o.kind !== "short").map((o) => (
                  <li key={o.path} className="flex items-center justify-between gap-2">
                    <span>{o.kind !== "other" && OUTPUT_HE[o.kind] ? OUTPUT_HE[o.kind] : <Bidi mono>{o.name}</Bidi>}</span>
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
