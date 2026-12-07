import { useEffect, useState } from "react";

import { Bidi, Button, Card } from "../common/ui";
import { actions, useApp } from "../../stores/app";

type P = Record<string, any>;   // eslint-disable-line @typescript-eslint/no-explicit-any
const lines = (v: unknown) => (Array.isArray(v) ? v.map(String).join("\n") : "");
const toList = (s: string) => s.split("\n").map((x) => x.trim()).filter(Boolean);

const PACING = [["fast", "מהיר"], ["balanced", "מאוזן"], ["relaxed", "רגוע"]] as const;
const HUMOR = [["low", "נמוכה"], ["medium", "בינונית"], ["high", "גבוהה"]] as const;
const TANGENT = [["strict", "קפדנית"], ["balanced", "מאוזנת"], ["loose", "מקלה"]] as const;

/** What the engine enforces no matter what the persona says. Read-only on purpose. */
export const ENGINE_CONTRACT = [
  "כל החלטת עריכה חייבת להסתמך על מזהי משפטים מהתמלול (למשל U0042); מזהה שלא קיים נפסל.",
  "הפלט של הבינה המלאכותית חייב להתאים לסכמת JSON קבועה, אחרת הוא נדחה ונוסה שוב.",
  "מגן נותני החסות: קטעי חסות מוגנים ולא נחתכים.",
  "תקרת הסרה: המנוע לא מוחק מעבר לאחוז מקסימלי מהפרק.",
  "מצב מקומי בלבד (NDA) חוסם כל שליחה לענן לפני כל קריאה.",
];

export function EditorProfileForm() {
  const { persona } = useApp();
  const parsed = ((persona as { parsed?: P } | null)?.parsed ?? null) as P | null;
  const [f, setF] = useState({ audience: "", pacing: "balanced", ePacing: "", humor: "medium", tangent: "balanced", hook: "", conv: "", red: "", rules: "" });
  const [saved, setSaved] = useState(false);
  useEffect(() => {
    if (!parsed) return;
    const ep = (parsed["editor_profile"] ?? {}) as P;
    setF({ audience: parsed["audience"] ?? "", pacing: parsed["pacing"] ?? "balanced", ePacing: ep["pacing"] ?? "",
           humor: ep["humor_tolerance"] ?? "medium", tangent: ep["tangent_strictness"] ?? "balanced", hook: ep["hook_style"] ?? "",
           conv: lines(ep["conventions"]), red: lines(parsed["red_lines"]), rules: lines((parsed["shorts"] as P | undefined)?.["hook_rules"]) });
  }, [parsed]);
  const set = (k: keyof typeof f) => (v: string) => { setF((s) => ({ ...s, [k]: v })); setSaved(false); };
  const name = (parsed?.["show"] as P | undefined)?.["name"] ?? "";
  const field = "w-full rounded-md border border-ink-700 bg-ink-950 p-2 text-sm";
  const sel = (label: string, key: keyof typeof f, opts: readonly (readonly [string, string])[]) => (
    <label className="block text-sm"><span className="mb-1 block text-slate-400">{label}</span>
      <select aria-label={label} className={field} value={f[key]} onChange={(e) => set(key)(e.target.value)}>
        {opts.map(([v, t]) => <option key={v} value={v}>{t}</option>)}
      </select></label>
  );
  const txt = (label: string, key: keyof typeof f) => (
    <label className="block text-sm"><span className="mb-1 block text-slate-400">{label}</span>
      <input aria-label={label} className={field} value={f[key]} onChange={(e) => set(key)(e.target.value)} /></label>
  );
  const area = (label: string, key: keyof typeof f) => (
    <label className="block text-sm"><span className="mb-1 block text-slate-400">{label} (שורה לכל כלל)</span>
      <textarea aria-label={label} rows={3} className={field} value={f[key]} onChange={(e) => set(key)(e.target.value)} /></label>
  );
  const save = () => {
    void actions.send({ type: "patch_persona", scope: "app", fields: {
      audience: f.audience, pacing: f.pacing, red_lines: toList(f.red), "shorts.hook_rules": toList(f.rules),
      "editor_profile.pacing": f.ePacing, "editor_profile.humor_tolerance": f.humor, "editor_profile.tangent_strictness": f.tangent,
      "editor_profile.hook_style": f.hook, "editor_profile.conventions": toList(f.conv) } } as never);
    setSaved(true);
  };
  return (
    <Card className="space-y-3" data-testid="editor-form">
      <h2 className="font-semibold">התאמה אישית של העורכת{name && <> · <Bidi>{name}</Bidi></>}</h2>
      <div className="grid gap-3 sm:grid-cols-2">
        {txt("קהל יעד", "audience")}
        {sel("קצב כללי", "pacing", PACING)}
        {txt("סגנון קצב העריכה", "ePacing")}
        {sel("סובלנות להומור", "humor", HUMOR)}
        {sel("קפדנות בחיתוך סטיות מהנושא", "tangent", TANGENT)}
        {txt("סגנון פתיח לקליפ", "hook")}
      </div>
      {area("מוסכמות הפרק", "conv")}
      {area("קווים אדומים", "red")}
      {area("כללי פתיח לקליפים", "rules")}
      <div className="flex items-center gap-3">
        <Button onClick={save} disabled={!parsed}>שמירת ההתאמה</Button>
        {saved && <span role="status" className="text-sm text-green-300">נשלח לשמירה</span>}
      </div>
      <details data-testid="engine-contract" className="rounded-md border border-ink-700 p-3 text-sm text-slate-400">
        <summary className="cursor-pointer text-slate-200">חוזה המנוע (לא ניתן לעריכה)</summary>
        <ul className="mt-2 list-disc space-y-1 ps-5">{ENGINE_CONTRACT.map((c) => <li key={c}>{c}</li>)}</ul>
      </details>
    </Card>
  );
}
