// The single pre-flight light above Start (KISS-5): green only when nothing known would make the run fail.
import { codeText } from "../i18n/he";
import type { ProjectSummary } from "../types/protocol";
import type { SetupChoices } from "./setup";

export interface ReadinessInput {
  summary: ProjectSummary | null;
  choices: SetupChoices;
  keys: { gemini: boolean; anthropic: boolean };
  missingAssets: string[];                 // assets the report mentions whose file is not on disk (engine `preflight`)
  reportRequired: boolean;
  engineReady: boolean;
}
export interface Readiness {
  ok: boolean;
  message: string;
}

export function readiness(i: ReadinessInput): Readiness {
  const bad = (m: string): Readiness => ({ ok: false, message: `🔴 ${m}` });
  if (!i.engineReady) return bad("המנוע עדיין לא מוכן");
  if (!i.summary) return bad("בחרו פרויקט");
  if (i.summary.locked_by) return bad(codeText("E_PROJECT_LOCKED"));
  if (!i.summary.inputs.some((f) => f.kind === "video")) return bad("חסר קובץ וידאו בתיקיית input");
  if (i.summary.inputs.some((f) => f.kind === "video" && !f.settled)) return bad("הקובץ עדיין מועתק. המתינו לסיום");
  if (i.choices.mode === "rough_cut" && i.reportRequired && !i.summary.inputs.some((f) => f.kind === "report")) return bad("חסר דוח עריכה (Rough-Cut)");
  for (const a of i.missingAssets) return bad(`חסר קובץ '${a}' שהוזכר בדוח`);
  if (i.choices.mode === "auto") {
    if (!i.choices.allowCloud) return { ok: true, message: "🟢 מוכן להרצה במצב אופליין מלא (ניקוי בלבד, בלי קליפים)" };
    if (!i.keys[i.choices.provider]) return bad(codeText("E_API_KEY_MISSING"));
  }
  return { ok: true, message: "🟢 הכול מוכן להרצה" };
}
