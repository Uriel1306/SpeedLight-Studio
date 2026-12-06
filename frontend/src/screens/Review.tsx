import { useEffect, useMemo, useState } from "react";

import { Badge, Bidi, Button, Card } from "../components/common/ui";
import { ReadOnlyFileViewer } from "../components/hub/ReadOnlyFileViewer";
import { codeText, formatClock, OUTPUT_HE } from "../i18n/he";
import * as engine from "../engine";
import { actions, nav, useApp } from "../stores/app";
import { metricStrip } from "../stores/metrics";

const DOT = { green: "bg-ok", yellow: "bg-warn", red: "bg-bad" } as const;

export function Review() {
  const { currentDir, projects, metrics, review, preview, submitting, pausedForReview } = useApp();
  const p = projects.find((x) => x.dir === currentDir) ?? null;
  const m = currentDir ? metrics[currentDir] ?? null : null;
  const [dropKeeps, setDropKeeps] = useState<Set<string>>(new Set());
  const [dropShorts, setDropShorts] = useState<Set<string>>(new Set());
  const [onlyFlagged, setOnlyFlagged] = useState(false);
  const [src, setSrc] = useState<string | null>(null);

  useEffect(() => {
    if (currentDir) void actions.send({ type: "get_review", project_dir: currentDir } as never);
  }, [currentDir]);
  useEffect(() => {
    if (!preview) return setSrc(null);
    void engine.fileUrl(preview.path).then(setSrc).catch(() => setSrc(null));
  }, [preview]);

  const keeps = useMemo(() => (review?.keeps ?? []).filter((k) => !onlyFlagged || k.confidence !== "green"), [review, onlyFlagged]);
  const toggle = (set: Set<string>, id: string, fn: (s: Set<string>) => void) => { const n = new Set(set); n.has(id) ? n.delete(id) : n.add(id); fn(n); };
  const dirty = dropKeeps.size + dropShorts.size > 0;
  const play = (a: number, b: number) => actions.preview(a, b);
  const allDropped = !!review && review.keeps.length > 0 && dropKeeps.size >= review.keeps.length;
  const strip = m ? metricStrip(m) : null;

  return (
    <div className="mx-auto max-w-6xl space-y-5 p-6">
      <header className="flex items-center justify-between">
        <h1 className="text-2xl font-bold">בדיקה: <Bidi>{p?.display_name ?? ""}</Bidi></h1>
        <Button variant="ghost" onClick={() => nav.go("hub")}>חזרה לפרויקטים</Button>
      </header>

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
                <article key={s.id} className={`rounded-lg border border-ink-700 p-3 ${dropShorts.has(s.id) ? "opacity-40" : ""}`}>
                  <div className="flex items-center justify-between gap-2">
                    <div className="font-medium"><Bidi mono>{s.id}</Bidi> · {s.title_he || "ללא כותרת"}</div>
                    <Badge tone="info">ציון {s.virality}</Badge>
                  </div>
                  <p data-testid={`rationale-${s.id}`} className="mt-1 text-sm text-slate-300">{s.rationale_line}</p>
                  <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-slate-400">
                    <Bidi mono>{formatClock(s.start_sec)} – {formatClock(s.end_sec)}</Bidi>
                    <Button variant="ghost" className="!px-2 !py-1" onClick={() => play(s.start_sec, s.end_sec)}>תצוגה מקדימה</Button>
                    <label className="flex items-center gap-1"><input type="checkbox" checked={!dropShorts.has(s.id)} onChange={() => toggle(dropShorts, s.id, setDropShorts)} />לכלול</label>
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
              <h2 className="font-semibold">קטעים שנשארו ({review?.keeps.length ?? 0})</h2>
              <label className="flex items-center gap-1 text-sm"><input type="checkbox" checked={onlyFlagged} onChange={(e) => setOnlyFlagged(e.target.checked)} />רק קטעים לבדיקה</label>
            </div>
            <ul className="max-h-96 space-y-1 overflow-auto">
              {keeps.map((k) => (
                <li key={k.id} className={`flex items-center gap-3 rounded px-2 py-1 text-sm hover:bg-ink-800 ${dropKeeps.has(k.id) ? "opacity-40" : ""}`}>
                  <span aria-label={k.confidence} className={`h-2.5 w-2.5 rounded-full ${DOT[k.confidence as keyof typeof DOT]}`} />
                  <Bidi mono>{k.id}</Bidi>
                  <Bidi mono>{formatClock(k.start_sec)} – {formatClock(k.end_sec)}</Bidi>
                  <span className="flex-1 truncate text-slate-400">{k.tags.join(" · ")}</span>
                  <button className="text-brand-400 hover:underline" onClick={() => play(k.start_sec, k.end_sec)}>נגן</button>
                  <label className="flex items-center gap-1"><input type="checkbox" aria-label={`לכלול ${k.id}`} checked={!dropKeeps.has(k.id)} onChange={() => toggle(dropKeeps, k.id, setDropKeeps)} /></label>
                </li>
              ))}
            </ul>
          </Card>

          {review && (review.chapters.length > 0 || review.markers.length > 0) && (
            <Card className="grid gap-4 md:grid-cols-2">
              <div><h2 className="mb-1 font-semibold">פרקים</h2>
                <ul className="space-y-1 text-sm">{review.chapters.map((c, i) => <li key={i}><Bidi mono>{formatClock(c.at_sec)}</Bidi> {c.title_he}</li>)}</ul></div>
              <div><h2 className="mb-1 font-semibold">סמנים</h2>
                <ul className="space-y-1 text-sm">{review.markers.map((mk, i) => <li key={i}><Badge>{mk.category}</Badge> <Bidi mono>{formatClock(mk.at_sec)}</Bidi> {mk.note}</li>)}</ul></div>
            </Card>
          )}
        </div>

        <aside className="space-y-4">
          <Card className="space-y-2">
            <h2 className="font-semibold">נגן בדיקה (480p)</h2>
            {src ? <video data-testid="review-player" src={src} controls className="w-full rounded bg-black" /> : <p className="text-sm text-slate-400">בחרו ״נגן״ ליד קטע כדי לראות אותו כאן.</p>}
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
          <Button disabled={(!dirty && !pausedForReview) || submitting || allDropped} className="w-full" onClick={() => void actions.submitReview([...dropKeeps], [...dropShorts])}>
            {pausedForReview ? "אישור וייצוא" : "החלת השינויים וייצוא מחדש"}
          </Button>
        </aside>
      </div>
      <ReadOnlyFileViewer />
    </div>
  );
}
