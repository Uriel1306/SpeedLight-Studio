import { useState } from "react";

import { Button, Card } from "../common/ui";

async function copy(text: string): Promise<boolean> {
  try { await navigator.clipboard.writeText(text); return true; } catch { return false; }
}

/** Clickable title ideas: a click copies the title (and, for a Short, can also make it the active title). */
export function IdeaList({ ideas, onPick, hint, testId }: { ideas: string[]; onPick?: (t: string) => void; hint: string; testId: string }) {
  const [done, setDone] = useState<string | null>(null);
  if (!ideas.length) return null;
  return (
    <ul data-testid={testId} className="space-y-1">
      {ideas.map((t) => (
        <li key={t}>
          <button type="button" title={hint} onClick={() => { void copy(t); onPick?.(t); setDone(t); setTimeout(() => setDone(null), 1800); }}
                  className="w-full rounded-md bg-ink-950 px-2.5 py-1.5 text-start text-[13px] text-slate-200 shadow-hair hover:bg-ink-750">
            {t}{done === t && <span className="ms-2 text-[11px] text-ok">{onPick ? "הוגדר ✓" : "הועתק ✓"}</span>}
          </button>
        </li>
      ))}
    </ul>
  );
}

/** Full-episode titles + the ready-to-paste YouTube description. */
export function EpisodeTitles({ ideas, description }: { ideas: string[]; description: string }) {
  const [copied, setCopied] = useState(false);
  if (!ideas.length && !description) return null;
  return (
    <Card className="space-y-3" data-testid="episode-titles">
      {ideas.length > 0 && (
        <div className="space-y-1.5">
          <h2 className="text-[15px] font-semibold">רעיונות לכותרת הפודקאסט</h2>
          <IdeaList ideas={ideas} hint="לחיצה מעתיקה את הכותרת" testId="episode-ideas" />
        </div>
      )}
      {description && (
        <div className="space-y-1.5">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-[15px] font-semibold">תקציר ליוטיוב</h2>
            <Button variant="ghost" onClick={() => void copy(description).then((ok) => { setCopied(ok); setTimeout(() => setCopied(false), 2000); })}>{copied ? "הועתק ✓" : "העתק תקציר"}</Button>
          </div>
          <pre data-testid="youtube-description" dir="rtl" className="max-h-60 overflow-auto whitespace-pre-wrap rounded-md bg-ink-950 p-3 text-[13px] leading-relaxed text-slate-200 shadow-hair">{description}</pre>
        </div>
      )}
    </Card>
  );
}
