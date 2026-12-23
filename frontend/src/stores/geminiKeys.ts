// The dynamic Gemini key list (Settings). Pure helpers: hydration from `api_key_status`, validation (same rules as the engine) and the save payload.
// A SAVED key's raw value never reaches the UI (only `last4`): it travels back as a row WITHOUT `key`, which the native layer keeps as it is.
import type { GeminiKeyEntry } from "../types/generated/Command";

export type Tier = GeminiKeyEntry["tier"];
/** Masked metadata the engine reports per saved key (`api_key_status.gemini_keys`). */
export interface GeminiKeyStatus { id: string; tier: Tier; label: string; last4: string; cap_ils?: number | null }
export interface GeminiKeyRow { id: string; label: string; tier: Tier; key: string; saved: boolean; last4: string; /** ₪ cap draft: "0" for free, "" = no cap (paid) */ cap: string }
/** One entry of the save payload: `key` is omitted for an unchanged saved key. */
export interface GeminiKeyPayload { id: string; tier: Tier; label: string; key?: string; cap_ils: number | null }

export const GEMINI_KEYS_NOTE = "להוספת מכסה יומית, כל מפתח חינמי צריך להיות מפרויקט נפרד ב-Google AI Studio. מפתחות בתשלום מחויבים לפי התעריף האמיתי של המודל (כולל helium/hydrogen).";
export const ONLY_PAID_NOTE = "הוגדרו רק מפתחות בתשלום: כל הקריאות (גם helium/hydrogen) יעברו במפתח בתשלום ויימנו בתקרת התקציב.";
export const ZERO_CAP_NOTE = "הגדרת תקרה של ₪0 למפתח בתשלום משביתה אותו ומשאירה את המערכת על מפתחות חינמיים בלבד.";
export const EMPTY_KEY_ERR = "הזינו מפתח API או מחקו את השורה";
export const CAP_ERR = "הזינו מספר חיובי בלבד (₪)";
export const DUP_KEY_ERR = "המפתח הזה כבר הוזן בשורה אחרת";

let seq = 0;
export const newRowId = (): string => `k${Date.now().toString(36)}${(seq++).toString(36)}`;
export const newRow = (): GeminiKeyRow => ({ id: newRowId(), label: "", tier: "free", key: "", saved: false, last4: "", cap: "0" });

/** Saved rows from the engine's masked status; an older status with only `gemini: true` becomes one unmasked legacy free row. */
export function hydrateRows(status: { gemini?: boolean; gemini_keys?: GeminiKeyStatus[] } | null | undefined): GeminiKeyRow[] {
  const list = status?.gemini_keys ?? [];
  if (list.length) return list.map((k) => ({ id: k.id, label: k.label ?? "", tier: k.tier, key: "", saved: true, last4: k.last4 ?? "", cap: k.tier === "free" ? "0" : k.cap_ils == null ? "" : String(k.cap_ils) }));
  return status?.gemini ? [{ id: "legacy", label: "", tier: "free", key: "", saved: true, last4: "", cap: "0" }] : [];
}

/** Empty = no cap; otherwise a plain non-negative decimal (no sign, letters or exponent). */
export const validCap = (c: string): boolean => c.trim() === "" || /^\d+(\.\d+)?$/.test(c.trim());
const capOf = (r: GeminiKeyRow): number | null => (r.tier === "free" ? 0 : r.cap.trim() === "" ? null : Number(r.cap));

/** Row id -> Hebrew error. A new row needs a key; identical typed keys (after trim) are refused. Zero rows (Anthropic only) is valid. */
export function validateRows(rows: GeminiKeyRow[]): Record<string, string> {
  const errs: Record<string, string> = {};
  const seen = new Map<string, string>();
  for (const r of rows) {
    const k = r.key.trim();
    if (r.tier === "paid" && !validCap(r.cap)) { errs[r.id] = CAP_ERR; continue; }
    if (!r.saved && !k) { errs[r.id] = EMPTY_KEY_ERR; continue; }
    if (!k) continue;
    if (seen.has(k)) errs[r.id] = DUP_KEY_ERR; else seen.set(k, r.id);
  }
  return errs;
}

export const hasFreeKey = (rows: GeminiKeyRow[]): boolean => rows.some((r) => r.tier === "free");
export const hasPaidKey = (rows: GeminiKeyRow[]): boolean => rows.some((r) => r.tier === "paid");
/** Free-only routing is DERIVED (no checkbox): Gemini with no "paid" key, or every "paid" key capped at ₪0. A paid key without its own cap_ils (older status) falls back to the global budget cap (an unloaded budget counts as ₪0). null = unlimited. */
export function deriveAutoFree(provider: string, keys: { gemini?: boolean; gemini_keys?: GeminiKeyStatus[] } | null | undefined, globalCapIls?: number | null): boolean {
  if (provider !== "gemini") return false;
  const paid = (keys?.gemini_keys ?? []).filter((k) => k.tier === "paid");
  return paid.every((k) => (k.cap_ils !== undefined ? k.cap_ils : globalCapIls === undefined ? 0 : globalCapIls) === 0);
}
export const onlyPaidKeys = (rows: GeminiKeyRow[]): boolean => rows.length > 0 && !hasFreeKey(rows);

export function toPayload(rows: GeminiKeyRow[]): GeminiKeyPayload[] {
  return rows.map((r) => ({ id: r.id, tier: r.tier, label: r.label.trim(), cap_ils: capOf(r), ...(r.key.trim() ? { key: r.key.trim() } : {}) }));
}

/** "(חינמי)" / "(בתשלום · label)" next to the active model: free calls cost ₪0, paid ones are billed. "" while the tier is unknown. */
export function keyTierSuffix(tier?: string | null, label?: string | null): string {
  if (tier !== "free" && tier !== "paid") return "";
  return tier === "free" ? (label ? ` (חינמי · ${label})` : " (חינמי)") : label ? ` (בתשלום · ${label})` : " (בתשלום)";
}

/** Same signature = nothing to save (typing, relabel, tier change, add or delete all change it). */
export const rowsSignature = (rows: GeminiKeyRow[]): string => JSON.stringify(rows.map((r) => [r.id, r.label, r.tier, r.key, r.saved, r.cap]));

const money = (n: number) => `₪${n.toFixed(2)}`;
/** The retired Gemini model (routes to a $4/$20 tier): never pre-selected nor offered, unless the user saved it explicitly. */
export const isRetiredModel = (id: string): boolean => /argon/i.test(id);

export interface PaidCapsSummary { unlimited: boolean; totalCap: number; active: { id: string; label: string; last4: string; cap: number | null }[] }
/** Effective total cap over the ACTIVE paid keys (`cap_ils > 0` or `null` = unlimited). Any unlimited key = unlimited total. A legacy paid entry with `cap_ils` omitted falls back to `globalCap`. No paid keys = 0. */
export function summarizePaidCaps(keys: GeminiKeyStatus[] | null | undefined, globalCap?: number | null): PaidCapsSummary {
  const active: PaidCapsSummary["active"] = [];
  for (const k of keys ?? []) {
    if (k.tier !== "paid") continue;
    const cap = k.cap_ils === undefined ? (globalCap === undefined ? 0 : globalCap) : k.cap_ils;
    if (cap === null || cap > 0) active.push({ id: k.id, label: k.label ?? "", last4: k.last4 ?? "", cap });
  }
  const unlimited = active.some((a) => a.cap === null);
  return { unlimited, totalCap: unlimited ? 0 : active.reduce((t, a) => t + (a.cap ?? 0), 0), active };
}

/** Effective cap for the UI: with a saved key list the paid keys' caps decide; with no list (older status) the global budget cap does (null = unlimited). */
export function effectiveCap(keys: GeminiKeyStatus[] | null | undefined, globalCap?: number | null): { unlimited: boolean; totalCap: number } {
  if (keys && keys.length) { const s = summarizePaidCaps(keys, globalCap); return { unlimited: s.unlimited, totalCap: s.totalCap }; }
  return { unlimited: globalCap === null, totalCap: globalCap ?? 0 };
}

/** One popover/summary line per saved key: `label|••••last4 (בתשלום): עד ₪10.00` / `(חינמי): ₪0`. */
export function keyCapLines(keys: GeminiKeyStatus[] | null | undefined, globalCap?: number | null): string[] {
  return (keys ?? []).map((k) => {
    const name = k.label || `••••${k.last4}`;
    if (k.tier === "free") return `${name} (חינמי): ₪0`;
    const cap = k.cap_ils === undefined ? (globalCap === undefined ? 0 : globalCap) : k.cap_ils;
    return `${name} (בתשלום): ${cap === null ? "ללא הגבלה" : cap === 0 ? "מושבת (₪0)" : `עד ${money(cap)}`}`;
  });
}

/** `נוצלו ₪X מתוך ₪Y` for one paid key (Y = its cap, `ללא הגבלה` when unlimited); spend comes by safe key id, never the key. */
export function keySpendLine(spent: number | undefined, cap: number | null): string {
  return `נוצלו ${money(spent ?? 0)} מתוך ${cap === null ? "ללא הגבלה" : money(cap)}`;
}
