import { ReadOnlyFileViewer } from "../components/hub/ReadOnlyFileViewer";
import { useState } from "react";

import { Badge, Bidi, Button, Card, RangeSlider } from "../components/common/ui";
import { ExamplePicker } from "../components/settings/ExamplePicker";
import { ModelPicker } from "../components/settings/ModelPicker";
import { MODE_HE } from "../i18n/he";
import { actions, nav, useApp } from "../stores/app";
import { readiness } from "../stores/readiness";

export function Setup() {
  const { currentDir, projects, choices, inheritedFrom, keys, engine } = useApp();
  const [drawer, setDrawer] = useState(false);
  const p = projects.find((x) => x.dir === currentDir) ?? null;
  const light = readiness({ summary: p, choices, keys, engineReady: engine.health === "ready", reportRequired: true, missingAssets: p?.missing_assets ?? [] });
  const videos = p?.inputs.filter((i) => i.kind === "video") ?? [];
  const reports = p?.inputs.filter((i) => i.kind === "report") ?? [];
  return (
    <div className="mx-auto max-w-4xl space-y-5 p-6">
      <header className="flex items-center justify-between">
        <h1 className="text-2xl font-bold">הגדרות הרצה: <Bidi>{p?.display_name ?? ""}</Bidi></h1>
        <Button variant="ghost" onClick={() => nav.go("hub")}>חזרה לפרויקטים</Button>
      </header>
      {inheritedFrom && <p data-testid="inherited" className="rounded-[4px] bg-blue-900/40 px-3 py-2 text-sm text-blue-200">ההגדרות הועתקו מהפרויקט האחרון: «<Bidi>{inheritedFrom}</Bidi>». אפשר לשנות כל דבר.</p>}

      <Card className="space-y-2">
        <h2 className="font-semibold">קבצים בתיקיית input</h2>
        {videos.length === 0 && <p className="text-sm text-red-300">לא נמצא וידאו. העתיקו את הקובץ לתיקיית input של הפרויקט.</p>}
        <ul className="space-y-1 text-sm">
          {p?.inputs.map((f) => (
            <li key={f.path} className="flex items-center gap-2">
              <Badge tone={f.kind === "video" ? "info" : f.kind === "report" ? "ok" : "neutral"}>{{ video: "וידאו", audio: "אודיו", report: "דוח", other: "אחר" }[f.kind as string] ?? f.kind}</Badge>
              <Bidi mono>{f.name}</Bidi>
              {!f.settled && <Badge tone="warn">עדיין מועתק</Badge>}
            </li>
          ))}
        </ul>
        {reports.length > 0 && choices.mode === "rough_cut" && p && (
          <Button variant="ghost" onClick={() => void actions.view(`${p.dir}/${reports[0]!.path}`.replace(/\\/g, "/"))}>הצגת הדוח (לקריאה בלבד)</Button>
        )}
      </Card>

      <Card className="space-y-3">
        <h2 className="font-semibold">מצב עריכה</h2>
        {(Object.keys(MODE_HE) as (keyof typeof MODE_HE)[]).map((m) => (
          <label key={m} className="flex items-center gap-2">
            <input type="radio" name="mode" checked={choices.mode === m} onChange={() => actions.setChoices({ mode: m })} />
            {MODE_HE[m]}
          </label>
        ))}
        <label className="flex items-center gap-2 border-t border-ink-700 pt-3">
          <input type="checkbox" checked={!choices.allowCloud} onChange={(e) => void actions.setPrivacy(!e.target.checked)} />
          <span>אופליין מלא: שום דבר לא נשלח לענן {choices.mode === "auto" && !choices.allowCloud && <Badge tone="warn">ללא קליפים וללא ניתוח AI</Badge>}</span>
        </label>
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={choices.pauseForReview} onChange={(e) => actions.setChoices({ pauseForReview: e.target.checked })} />
          עצירה לבדיקה אנושית לפני הייצוא
        </label>
      </Card>

      {choices.mode === "auto" && (
        <Card className="space-y-3">
          <label className="flex items-center gap-2 font-semibold">
            <input type="checkbox" checked={choices.shortsOn} onChange={(e) => actions.setChoices({ shortsOn: e.target.checked })} />
            הפקת קליפים קצרים (Shorts)
          </label>
          {choices.shortsOn && (
            <>
              <RangeSlider label="מספר קליפים" min={1} max={20} low={choices.shorts.min_count} high={choices.shorts.max_count}
                           onChange={(lo, hi) => actions.setChoices({ shorts: { ...choices.shorts, min_count: lo, max_count: hi } })} />
              <RangeSlider label="משך קליפ" unit=" שנ׳" min={15} max={180} step={5} low={choices.shorts.min_duration_sec} high={choices.shorts.max_duration_sec}
                           onChange={(lo, hi) => actions.setChoices({ shorts: { ...choices.shorts, min_duration_sec: lo, max_duration_sec: hi } })} />
              {p && <ExamplePicker projectDir={p.dir} selected={p.selected_short_example_ids} />}
            </>
          )}
          {choices.allowCloud && (
            <div className="border-t border-ink-700 pt-3">
              <button className="text-sm text-brand-400 hover:underline" aria-expanded={drawer} onClick={() => setDrawer(!drawer)}>
                מפתח ומודל AI {drawer ? "▴" : "▾"} {!keys[choices.provider] && <Badge tone="warn">חסר מפתח</Badge>}
              </button>
              {drawer && <div className="mt-3"><ModelPicker /></div>}
            </div>
          )}
        </Card>
      )}

      <div className="sticky bottom-0 flex items-center justify-between gap-4 rounded-[4px] border border-ink-700 bg-ink-900 p-4">
        <p data-testid="readiness" aria-live="polite" className={light.ok ? "text-green-300" : "text-red-300"}>{light.message}</p>
        <Button disabled={!light.ok} onClick={() => void actions.start()}>התחלת עיבוד</Button>
      </div>
      <ReadOnlyFileViewer />
    </div>
  );
}
