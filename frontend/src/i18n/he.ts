import catalog from "../types/generated/errorCatalog.json";

export const APP_NAME = "סטודיו במהירות האור";
export const COPYRIGHT = "© גוגיאל — כל הזכויות שמורות";

/** Hebrew text for an engine error/warning code. Unknown codes fall back to the code itself (never to English prose). */
export function codeText(code: string, fallback?: string): string {
  const c = catalog as { errors: Record<string, { he: string }>; warnings: Record<string, string> };
  return c.errors[code]?.he ?? c.warnings[code] ?? fallback ?? code;
}

export function isRetryable(code: string): boolean {
  return (catalog as { errors: Record<string, { retryable: boolean }> }).errors[code]?.retryable ?? false;
}

export const allCodes = (): string[] => {
  const c = catalog as { errors: Record<string, unknown>; warnings: Record<string, unknown> };
  return [...Object.keys(c.errors), ...Object.keys(c.warnings)];
};

export const STAGE_HE: Record<string, string> = {
  ingest: "הכנת המדיה",
  transcribe: "תמלול",
  decide: "קבלת החלטות עריכה",
  review: "בדיקה",
  optimize: "בניית ציר זמן",
  export: "ייצוא",
};

export const STAGE_STATUS_HE = { cached: "מהקאש", running: "רץ", done: "הושלם", pending: "ממתין", failed: "נכשל" } as const;

export const MODE_HE = { rough_cut: "ביצוע דוח עריכה (Rough-Cut)", auto: "עריכה אוטומטית עם AI" } as const;

export const OUTPUT_HE: Record<string, string> = {
  master: "פודקאסט נקי (MP4)", srt_full: "כתוביות (SRT)", transcript_txt: "תמלול (TXT)", report: "דוח זמנים", edit_sheet: "דוח עריכה מהראף", titles: "כותרות ותקציר ליוטיוב",
  xmeml: "Premiere (XML)", fcpxml: "Final Cut (FCPXML)", otio: "OpenTimelineIO", edl_markers: "סמנים ל-DaVinci (EDL)",
  shorts_rationale: "נימוקי הקליפים", short: "קליפ קצר",
  cold_open: "פתיח טיזר (MP4)", cold_open_srt: "כתוביות פתיח טיזר (SRT)", cold_open_ass: "כתוביות מעוצבות לפתיח",
  other: "קובץ",
};

export const CATEGORY_HE: Record<string, string> = { hook: "הוק חזק", story: "סיפור", banter: "שיא שיחה", tangent: "סטייה", housekeeping: "ניהול שוטף", sponsor: "חסות" };
export const ARCHETYPE_HE: Record<string, string> = { story: "סיפור מביך", hot_take: "הצהרה חריפה", dilemma: "דילמה", banter: "עקיצה" };
export const REASON_HE: Record<string, string> = { dry_small_talk: "סמול טוק יבש — הוסר", long_dead_air: "הפסקה ארוכה — הוסרה", major_stutter_retake: "גמגום / טייק חוזר — הוסר", sponsor_mistake: "טעות בחסות — הוסרה", topic_drop: "נושא שלם — הוסר" };
export const TAG_HE: Record<string, string> = { sponsor: "חסות", both_frames: "בשני הפריימים", unpaired: "ללא זוג", restored: "שוחזר" };
export const MARKER_HE: Record<string, string> = { CAM: "מצלמה", NOTE: "הערה", SPONSOR: "חסות", BEAT: "ביט", JUMP_CUT_CHECK: "בדיקת ג׳אמפ-קאט" };
export const ROLE_HE: Record<string, string> = { hook: "הוק", setup: "רקע", escalation: "הסלמה", punchline: "פאנץ׳" };

export const PROVIDER_HE = { gemini: "Google Gemini", anthropic: "Anthropic Claude" } as const;

export function formatBytes(n: number): string {
  if (n < 1000) return `${n} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let v = n / 1000;
  let i = 0;
  while (v >= 1000 && i < units.length - 1) {
    v /= 1000;
    i += 1;
  }
  return `${v >= 100 ? v.toFixed(0) : v.toFixed(1)} ${units[i]}`;
}

export function formatClock(sec: number): string {
  const s = Math.max(0, Math.round(sec));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  const p = (x: number) => String(x).padStart(2, "0");
  return `${p(h)}:${p(m)}:${p(r)}`;
}

export function formatDuration(sec: number): string {
  return sec < 90 ? `${Math.round(sec)} שנ׳` : `${(sec / 60).toFixed(1)} דק׳`;
}
