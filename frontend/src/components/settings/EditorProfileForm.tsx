import { useEffect, useRef, useState } from "react";

import { Bidi, Button, Card, RangeSlider } from "../common/ui";
import { actions, useApp } from "../../stores/app";

type P = Record<string, any>;   // eslint-disable-line @typescript-eslint/no-explicit-any
const lines = (v: unknown) => (Array.isArray(v) ? v.map(String).join("\n") : "");
const toList = (s: string) => s.split("\n").map((x) => x.trim()).filter(Boolean);
const clamp = (n: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, n));

const PACING = [["fast", "מהיר"], ["balanced", "מאוזן"], ["relaxed", "רגוע"]] as const;
const HUMOR = [["low", "נמוכה"], ["medium", "בינונית"], ["high", "גבוהה"]] as const;
const BEAM = [[5, "דיוק מרבי (מומלץ)"], [1, "טיוטה מהירה"]] as const;
const TANGENT_VALUES = ["loose", "balanced", "strict"] as const;

/** What the engine always does, whatever the settings say. Plain words, read-only. */
export const ENGINE_CONTRACT = [
  "כל החלטת עריכה מתבססת על משפטים שבאמת קיימים בתמלול. משפט שהבינה המלאכותית המציאה נפסל.",
  "התשובה של הבינה המלאכותית חייבת להיות במבנה קבוע, אחרת היא נדחית ומתבקשת שוב.",
  "קטעי חסות מוגנים ולא נחתכים לעולם.",
  "יש תקרה למה שמותר להסיר מהפרק, כדי שלא יימחק יותר מדי.",
  "במצב אופליין מלא שום דבר לא נשלח לענן.",
  "קובץ המקור שלכם לא משתנה אף פעם. כל התוצרים נוצרים כקבצים חדשים.",
];

function Pills<T extends string | number>({ label, value, options, onChange }: {
  label: string; value: T | null; options: readonly (readonly [T, string])[]; onChange: (v: T) => void;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="space-y-1 text-sm">
      <span className="block text-slate-400">{label}</span>
      <div className="flex flex-wrap gap-1">
        {options.map(([v, t]) => (
          <button key={String(v)} type="button" role="radio" aria-checked={value === v} onClick={() => onChange(v)}
                  className={`rounded-full border px-3 py-1 ${value === v ? "border-brand-400 bg-brand-600 text-white" : "border-ink-700 bg-ink-800 text-slate-300 hover:bg-ink-700"}`}>{t}</button>
        ))}
      </div>
    </div>
  );
}

function Slider({ label, left, right, min, max, step = 1, value, shown, onChange }: {
  label: string; left: string; right: string; min: number; max: number; step?: number; value: number; shown?: string; onChange: (v: number) => void;
}) {
  return (
    <div className="space-y-1 text-sm">
      <div className="flex justify-between"><span className="text-slate-300">{label}</span>{shown && <Bidi>{shown}</Bidi>}</div>
      <input aria-label={label} type="range" min={min} max={max} step={step} value={value} className="w-full accent-brand-500" onChange={(e) => onChange(Number(e.target.value))} />
      <div className="flex justify-between text-xs text-slate-500"><span>{left}</span><span>{right}</span></div>
    </div>
  );
}

export function EditorProfileForm() {
  const { persona } = useApp();
  const parsed = ((persona as { parsed?: P } | null)?.parsed ?? null) as P | null;
  const [f, setF] = useState({
    audience: "", pacing: "balanced", ePacing: "", humor: "medium", hook: "", conv: "", red: "", rules: "", hot: "",
    tight: 40, tangent: 1, dedup: 70, dur: [25, 60] as [number, number], count: [3, 8] as [number, number], beam: 5,
  });
  const [saved, setSaved] = useState(false);
  const orig = useRef({ tight: 40, tangent: 1 });   // slider-derived engine values are only rewritten when the editor moves that slider
  useEffect(() => { void actions.send({ type: "get_persona", scope: "app" } as never); }, []);
  useEffect(() => {
    if (!parsed) return;
    const ep = (parsed["editor_profile"] ?? {}) as P, cl = (parsed["cleanup"] ?? {}) as P, sh = (parsed["shorts"] ?? {}) as P, asr = (parsed["asr"] ?? {}) as P;
    const tight0 = clamp(Math.round((1000 - (cl["max_silence_ms"] ?? 700)) / 6), 0, 100);
    const tangent0 = Math.max(0, TANGENT_VALUES.indexOf((ep["tangent_strictness"] ?? "balanced") as never));
    orig.current = { tight: tight0, tangent: tangent0 };
    setF({
      audience: parsed["audience"] ?? "", pacing: parsed["pacing"] ?? "balanced", ePacing: ep["pacing"] ?? "", humor: ep["humor_tolerance"] ?? "medium",
      hook: ep["hook_style"] ?? "", conv: lines(ep["conventions"]), red: lines(parsed["red_lines"]), rules: lines(sh["hook_rules"]), hot: lines(asr["hotwords"]),
      tight: clamp(Math.round((1000 - (cl["max_silence_ms"] ?? 700)) / 6), 0, 100),
      tangent: Math.max(0, TANGENT_VALUES.indexOf((ep["tangent_strictness"] ?? "balanced") as never)),
      dedup: Math.round((sh["overlap_dedup_threshold"] ?? 0.7) * 100),
      dur: [sh["min_duration_sec"] ?? 25, sh["max_duration_sec"] ?? 60], count: [sh["min_count"] ?? 3, sh["max_count"] ?? 8], beam: asr["beam_size"] ?? 5,
    });
  }, [parsed]);
  const set = <K extends keyof typeof f>(k: K) => (v: (typeof f)[K]) => { setF((s) => ({ ...s, [k]: v })); setSaved(false); };
  const name = (parsed?.["show"] as P | undefined)?.["name"] ?? "";
  const field = "w-full rounded-md border border-ink-700 bg-ink-950 p-2 text-sm";
  const txt = (label: string, key: "audience" | "ePacing" | "hook") => (
    <label className="block text-sm"><span className="mb-1 block text-slate-400">{label}</span>
      <input aria-label={label} className={field} value={f[key]} onChange={(e) => set(key)(e.target.value)} /></label>
  );
  const area = (label: string, key: "conv" | "red" | "rules" | "hot", hint = "שורה לכל כלל") => (
    <label className="block text-sm"><span className="mb-1 block text-slate-400">{label} ({hint})</span>
      <textarea aria-label={label} rows={3} className={field} value={f[key]} onChange={(e) => set(key)(e.target.value)} /></label>
  );
  const save = () => {
    void actions.send({ type: "patch_persona", scope: "app", fields: {
      audience: f.audience, pacing: f.pacing, red_lines: toList(f.red), "shorts.hook_rules": toList(f.rules),
      "editor_profile.pacing": f.ePacing, "editor_profile.humor_tolerance": f.humor, "editor_profile.hook_style": f.hook, "editor_profile.conventions": toList(f.conv),
      ...(f.tight !== orig.current.tight ? { "cleanup.max_silence_ms": 1000 - 6 * f.tight, "cleanup.target_pause_ms": Math.round(400 - 2.5 * f.tight) } : {}),
      ...(f.tangent !== orig.current.tangent ? { "editor_profile.tangent_strictness": TANGENT_VALUES[f.tangent], "cleanup.remove_tangents": f.tangent === 2 } : {}),
      "shorts.overlap_dedup_threshold": f.dedup / 100, "shorts.min_duration_sec": f.dur[0], "shorts.max_duration_sec": f.dur[1],
      "shorts.min_count": f.count[0], "shorts.max_count": f.count[1], "asr.beam_size": f.beam, "asr.hotwords": toList(f.hot) } } as never);
    setSaved(true);
  };
  return (
    <Card className="space-y-4" data-testid="editor-form">
      <h2 className="font-semibold">התאמה אישית של העורכת{name && <> · <Bidi>{name}</Bidi></>}</h2>

      <section className="space-y-3">
        <h3 className="text-sm font-semibold text-slate-200">מדדי עריכה</h3>
        <Slider label="רמת הידוק העריכה" left="טבעי ונושם" right="הדוק" min={0} max={100} step={5} value={f.tight} shown={`${f.tight}%`} onChange={set("tight")} />
        <Slider label="קשיחות חיתוך סטיות מהנושא" left="שומר דינמיקה וצחוקים" right="ממוקד נושא" min={0} max={2} value={f.tangent} onChange={set("tangent")} />
        <Pills label="סובלנות להומור" value={f.humor} options={HUMOR} onChange={set("humor")} />
        <Pills label="קצב כללי" value={f.pacing} options={PACING} onChange={set("pacing")} />
        <Pills label="רמת דיוק התמלול המקומי" value={f.beam} options={BEAM} onChange={set("beam")} />
      </section>

      <section className="space-y-3">
        <h3 className="text-sm font-semibold text-slate-200">שורטס</h3>
        <Slider label="סף מיזוג שורטס חופפים" left="מאחד יותר" right="מאחד פחות" min={50} max={90} step={5} value={f.dedup} shown={`${f.dedup}%`} onChange={set("dedup")} />
        <RangeSlider label="אורך שורט" unit=" שנ׳" min={15} max={180} step={5} low={f.dur[0]} high={f.dur[1]}
                     onChange={(lo, hi) => hi - lo >= 10 && set("dur")([lo, hi])} />
        <RangeSlider label="כמות שורטס לפרק" min={1} max={20} low={f.count[0]} high={f.count[1]} onChange={(lo, hi) => set("count")([lo, hi])} />
        {txt("סגנון פתיח לקליפ", "hook")}
        {area("חוקי פתיחה וסגירה של שורט", "rules")}
      </section>

      <section className="space-y-3">
        <h3 className="text-sm font-semibold text-slate-200">אופי התוכנית</h3>
        <div className="grid gap-3 sm:grid-cols-2">{txt("קהל יעד", "audience")}{txt("סגנון קצב העריכה", "ePacing")}</div>
        {area("מה אסור לחתוך (קווים אדומים)", "red")}
        {area("מוסכמות הפרק", "conv")}
        {area("מילות מפתח לזיהוי שמות בתמלול", "hot", "מילה או שם בכל שורה")}
      </section>

      <div className="flex items-center gap-3">
        <Button onClick={save} disabled={!parsed}>שמירת ההתאמה</Button>
        {saved && <span role="status" className="text-sm text-green-300">נשלח לשמירה</span>}
      </div>
      <details data-testid="engine-contract" className="rounded-md border border-ink-700 p-3 text-sm text-slate-400">
        <summary className="cursor-pointer text-slate-200">מה המנוע שומר אוטומטית</summary>
        <ul className="mt-2 list-disc space-y-1 ps-5">{ENGINE_CONTRACT.map((c) => <li key={c}>{c}</li>)}</ul>
      </details>
    </Card>
  );
}
