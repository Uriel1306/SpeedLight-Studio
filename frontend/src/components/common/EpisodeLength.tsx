import { formatClock } from "../../i18n/he";
import type { EpisodeChoice } from "../../stores/setup";
import { Bidi, NumberRange } from "./ui";

/** The final length of the full episode: a range the cut aims at, or no target at all. `sourceSec` = the recording's length when it is known. */
export function EpisodeLength({ value, onChange, sourceSec = null, disabled = false }: { value: EpisodeChoice; onChange: (v: EpisodeChoice) => void; sourceSec?: number | null; disabled?: boolean }) {
  return (
    <div className="space-y-3" data-testid="episode-length">
      {sourceSec !== null && <p data-testid="source-duration" className="text-[12px] text-slate-400">אורך ההקלטה: <Bidi mono>{formatClock(sourceSec)}</Bidi></p>}
      <div role="radiogroup" aria-label="אורך הפרק הסופי" className="flex flex-wrap gap-4 text-[13px]">
        <label className="flex items-center gap-1.5"><input type="radio" name="episode-length" disabled={disabled} checked={value.mode === "range"} onChange={() => onChange({ ...value, mode: "range" })} />טווח דקות</label>
        <label className="flex items-center gap-1.5"><input type="radio" name="episode-length" disabled={disabled} checked={value.mode === "ai_decides"} onChange={() => onChange({ ...value, mode: "ai_decides" })} />שה-AI יחליט</label>
      </div>
      {value.mode === "range" ? (
        <>
          <NumberRange label="אורך הפרק" unit=" דקות" min={5} max={600} step={5} clamp low={value.min_min} high={value.max_min} onChange={(lo, hi) => onChange({ ...value, min_min: lo, max_min: hi })} />
          {sourceSec !== null && sourceSec <= value.max_min * 60 && <p data-testid="already-short" className="text-[12px] text-slate-400">ההקלטה כבר קצרה מהמקסימום, ולכן לא יוסרו ממנה נושאים שלמים.</p>}
        </>
      ) : <p className="text-[12px] text-slate-400">בלי יעד אורך: יוסרו רק נושאים שה-AI מסמן כחלשים, ולפחות חצי מהפרק נשאר.</p>}
    </div>
  );
}
