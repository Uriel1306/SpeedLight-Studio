// Pure view-model helpers for the "Quiet X-Ray" processing view (KISS-3).
import { PROVIDER_HE, STAGE_STATUS_HE } from "../i18n/he";
import type { SetupChoices } from "./setup";
import type { StageView } from "./reduce";

export function stageBadge(s: StageView): { text: string; tone: "neutral" | "ok" | "info" | "bad" | "warn" } {
  switch (s.status) {
    case "cached": return { text: STAGE_STATUS_HE.cached, tone: "info" };
    case "done": return { text: STAGE_STATUS_HE.done, tone: "ok" };
    case "failed": return { text: STAGE_STATUS_HE.failed, tone: "bad" };
    case "running":
      return { text: s.chunks ? `${STAGE_STATUS_HE.running} (${s.chunk ?? 0}/${s.chunks})` : `${STAGE_STATUS_HE.running} (${Math.round(s.percent)}%)`, tone: "warn" };
    default: return { text: STAGE_STATUS_HE.pending, tone: "neutral" };
  }
}

/** What leaves the machine: nothing (rough-cut, or the privacy switch), or text only to the chosen provider. Audio/video never leave. */
export function privacyBadge(c: Pick<SetupChoices, "mode" | "allowCloud" | "provider">): { text: string; tone: "ok" | "warn" } {
  if (c.mode === "rough_cut" || !c.allowCloud) return { text: "אופליין מלא", tone: "ok" };
  return { text: `${PROVIDER_HE[c.provider].split(" ")[1] ?? PROVIDER_HE[c.provider]} (טקסט בלבד)`, tone: "warn" };
}

const FIX_HE: Record<string, string> = {
  W_VFR_DETECTED: "זוהה וידאו בקצב משתנה (VFR)",
  W_VFR_CONFORMED: "הוידאו הומר אוטומטית לקצב קבוע (VFR→CFR)",
  W_TIER_CHANGED: "הוקצו משאבים לפי הזיכרון הפנוי",
  W_REVIEW_AUTO_APPROVED: "הבדיקה אושרה אוטומטית",
  W_NO_ROOM_TONE: "לא נמצא רעש רקע נקי, הושתקו חיבורים בלי מילוי",
};
export const autoFixText = (code: string): string => FIX_HE[code] ?? code;

export function driftText(driftSec: number | null): string | null {
  if (driftSec === null) return null;
  const sign = driftSec >= 0 ? "+" : "−";
  return `סטיית שעון בדוח העריכה: Δt = ${sign}${Math.abs(driftSec).toFixed(1)} שנ׳ (תוקנה אוטומטית)`;
}
