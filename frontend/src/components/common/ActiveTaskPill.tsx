import { useApp } from "../../stores/app";
import { actions } from "../../stores/app";
import { activeTask } from "../../stores/activeTask";
import { Bidi } from "./ui";

/** Top-bar pill, visible on every screen while the engine runs a background task: what runs, its step / percent / model, and a stop button. */
export function ActiveTaskPill() {
  const t = activeTask(useApp());
  if (!t) return null;
  const parts = [t.stage, t.percent !== null ? `${Math.round(t.percent)}%` : null, t.model].filter(Boolean);
  return (
    <span data-testid="active-task" role="status" aria-live="polite"
          className="inline-flex h-6 max-w-[420px] items-center gap-1.5 rounded-full bg-brand-500/12 px-2.5 text-[12px] font-medium text-sky-200 ring-1 ring-inset ring-brand-400/30">
      <span aria-hidden="true" className="pulse-soft">⚙️</span>
      <span className="truncate"><Bidi>{t.name}</Bidi>{parts.length > 0 && <> · <Bidi>{parts.join(" · ")}</Bidi></>}</span>
      <button type="button" data-testid="active-task-cancel" aria-label="עצור את המשימה הפעילה"
              className="shrink-0 rounded-full bg-red-500/20 px-2 text-[11px] text-red-200 hover:bg-red-500/30" onClick={() => void actions.cancel()}>עצור</button>
    </span>
  );
}
