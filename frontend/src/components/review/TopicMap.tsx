import type { EventOf } from "../../types/protocol";
import { codeText, formatClock, REASON_HE } from "../../i18n/he";
import { Badge, Bidi, Card } from "../common/ui";

type Review = EventOf<"review_data">;
export type Topic = NonNullable<Review["topic_map"]>[number];
export type SeamNote = { where: string; at_sec: number; note_he: string };
export type TopicGap = { id: string; start_sec: number; end_sec: number; reason?: string };
export type Picks = { dropKeeps: Set<string>; restoreGaps: Set<string> };

export const TOPIC_WARNINGS = ["W_EPISODE_OVER_TARGET", "W_EPISODE_UNDER_MIN", "W_TOPIC_MAP_FALLBACK", "W_SEAM_CHECK_SKIPPED", "W_CUES_FAILED"];

/** Is any part of the topic in the cut right now? (A dropped topic has no keeps, only removed stretches that can be put back.) */
export function topicIncluded(t: Topic, p: Picks): boolean {
  return t.keep_ids.length > 0 ? t.keep_ids.some((k) => !p.dropKeeps.has(k)) : t.gap_ids.some((g) => p.restoreGaps.has(g));
}

/** One click on a topic = the same drops / restores the segment list makes one by one. Cuts inside a kept topic stay cut. A sponsor can come back but never go. */
export function toggleTopic(t: Topic, p: Picks): Picks {
  const on = topicIncluded(t, p);
  if (on && t.is_sponsor) return p;
  const dropKeeps = new Set(p.dropKeeps);
  const restoreGaps = new Set(p.restoreGaps);
  for (const k of t.keep_ids) on ? dropKeeps.add(k) : dropKeeps.delete(k);
  if (on) t.gap_ids.forEach((g) => restoreGaps.delete(g));
  else if (t.keep_ids.length === 0) t.gap_ids.forEach((g) => restoreGaps.add(g));
  return { dropKeeps, restoreGaps };
}

export function TopicMap({ topics, picks, warnings, notes, gaps = [], onChange, onPlay }: {
  topics: Topic[]; picks: Picks; gaps?: TopicGap[]; warnings: string[]; notes: SeamNote[]; onChange: (p: Picks) => void; onPlay: (start: number, end: number) => void;
}) {
  const shown = warnings.filter((w) => TOPIC_WARNINGS.includes(w));
  return (
    <Card className="space-y-2" data-testid="topic-map">
      <h2 className="text-[15px] font-semibold">מפת הנושאים</h2>
      {shown.map((w) => <p key={w} role="alert" data-testid={`topic-warning-${w}`} className="rounded-lg bg-yellow-500/10 p-2 text-[13px] text-yellow-200">⚠ {codeText(w)}</p>)}
      <ul className="space-y-1">
        {topics.map((t) => {
          const on = topicIncluded(t, picks);
          const cuts = on && t.keep_ids.length > 0 ? gaps.filter((g) => t.gap_ids.includes(g.id)) : [];      // what was cut INSIDE a topic that stayed
          const flip = (id: string) => {
            const restoreGaps = new Set(picks.restoreGaps);
            if (!restoreGaps.delete(id)) restoreGaps.add(id);
            onChange({ ...picks, restoreGaps });
          };
          return (
            <li key={t.id} data-testid={`topic-${t.id}`} data-included={on} className={`rounded-md border-s-2 py-1.5 pe-2.5 ps-3 text-[13px] ${on ? "border-ok" : "border-bad bg-red-500/10"}`}>
              <div className="flex flex-wrap items-center gap-2">
                <Bidi mono>{formatClock(t.start)}–{formatClock(t.end)}</Bidi>
                <span dir="auto" className="min-w-0 flex-1 font-medium text-slate-100">{t.topic || "ללא כותרת"}</span>
                {t.is_sponsor ? <Badge tone="info">חסות</Badge> : <Badge>ערך <Bidi>{t.value_score}</Bidi></Badge>}
                {!on && <Badge tone="bad">מחוץ לפרק</Badge>}
                <button type="button" aria-label={`נגן נושא ${t.id}`} onClick={() => onPlay(t.start, Math.min(t.end, t.start + 60))} className="rounded-md bg-ink-800 px-2 py-0.5 text-[12px] shadow-hair hover:bg-ink-750">נגן דקה ראשונה</button>
                {!(on && t.is_sponsor) && (
                  <button type="button" aria-pressed={on} aria-label={`${on ? "הסרת" : "החזרת"} נושא ${t.id}`} onClick={() => onChange(toggleTopic(t, picks))}
                          className="rounded-md bg-ink-800 px-2 py-0.5 text-[12px] shadow-hair hover:bg-ink-750">{on ? "הסר מהפרק" : "החזר לפרק"}</button>
                )}
              </div>
              {t.dropped && t.drop_reason && <p dir="auto" className="mt-1 text-[12px] text-slate-300">סיבת ההסרה: {t.drop_reason}</p>}
              {cuts.length > 0 && (
                <details className="mt-1 text-[12px] text-slate-300" data-testid={`cuts-${t.id}`}>
                  <summary className="cursor-pointer">הוסר בתוך הנושא (<Bidi>{cuts.length}</Bidi>)</summary>
                  <ul className="mt-1 space-y-1 ps-3">
                    {cuts.map((g) => {
                      const back = picks.restoreGaps.has(g.id);
                      return (
                        <li key={g.id} className="flex flex-wrap items-center gap-2">
                          <Bidi mono>{formatClock(g.start_sec)}–{formatClock(g.end_sec)}</Bidi>
                          <span className="min-w-0 flex-1">{back ? "הוחזר לפרק" : REASON_HE[g.reason ?? ""] ?? "הוסר"}</span>
                          <button type="button" aria-label={`נגן ${g.id} מתוך הנושא`} onClick={() => onPlay(g.start_sec, g.end_sec)} className="rounded-md bg-ink-800 px-2 py-0.5 shadow-hair hover:bg-ink-750">נגן</button>
                          <button type="button" aria-pressed={back} aria-label={`${back ? "ביטול החזרת" : "החזרת"} ${g.id}`} onClick={() => flip(g.id)} className="rounded-md bg-ink-800 px-2 py-0.5 shadow-hair hover:bg-ink-750">{back ? "הסר שוב" : "החזר"}</button>
                        </li>
                      );
                    })}
                  </ul>
                </details>
              )}
            </li>
          );
        })}
      </ul>
      <SeamNotes notes={notes} />
    </Card>
  );
}

export function SeamNotes({ notes }: { notes: SeamNote[] }) {
  if (!notes.length) return null;
  return (
    <div data-testid="seam-notes" className="text-[12px] text-slate-300">
      <div className="font-medium">חיבורים שכדאי לבדוק</div>
      <ul>{notes.map((n, i) => <li key={i}><Bidi mono>{formatClock(n.at_sec)}</Bidi> <span dir="auto">{n.note_he}</span></li>)}</ul>
    </div>
  );
}
