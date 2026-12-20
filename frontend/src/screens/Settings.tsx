import { useEffect } from "react";

import { Badge, Bidi, Button, Card } from "../components/common/ui";
import { AppearanceCard } from "../components/settings/AppearanceCard";
import { AutoSetupCard } from "../components/settings/AutoSetupCard";
import { EditorProfileForm } from "../components/settings/EditorProfileForm";
import { BudgetCard } from "../components/settings/BudgetCard";
import { IntelligenceSection } from "../components/settings/IntelligenceSection";
import { ShortsLibrary } from "../components/settings/ShortsLibrary";
import { ModelPicker } from "../components/settings/ModelPicker";
import { APP_NAME, COPYRIGHT, formatBytes } from "../i18n/he";
import { actions, nav, useApp } from "../stores/app";

/** The assets map (opening/transition files) is edited by the engine's owner, never as code here: the editor only sees what is ready. */
function AssetsStatus() {
  const { assets } = useApp();
  useEffect(() => { void actions.send({ type: "get_assets_map", scope: "app" } as never); }, []);
  const entries = Object.entries(assets?.availability ?? {});
  if (entries.length === 0) return null;
  return (
    <Card className="space-y-2" data-testid="assets-status">
      <h2 className="font-semibold">קובצי פתיח ומעברים</h2>
      <ul className="flex flex-wrap gap-2 text-sm">
        {entries.map(([k, ok]) => <li key={k}><Badge tone={ok ? "ok" : "warn"}><Bidi mono>{k}</Bidi> {ok ? "מוכן" : "חסר קובץ"}</Badge></li>)}
      </ul>
    </Card>
  );
}

/** Maintenance: a key-free copy of the engine log for support, and the preview clips that pile up in every project. */
function Diagnostics() {
  const { diag, previewCleaned } = useApp();
  return (
    <Card className="space-y-2" data-testid="diagnostics">
      <h2 className="font-semibold">תחזוקה ואבחון</h2>
      <div className="flex flex-wrap gap-2">
        <Button variant="ghost" onClick={() => void actions.exportDiagnostics()}>ייצא לוג תקלות</Button>
        <Button variant="ghost" onClick={() => void actions.cleanPreview()}>נקה קבצי תצוגה מקדימה</Button>
      </div>
      {diag && <p role="status" className="text-[13px] text-green-300">הלוג נשמר (מפתחות API הוסתרו): <Bidi mono>{diag.path}</Bidi>
        {diag.inWorkspace && <button className="ms-2 text-brand-400 hover:underline" onClick={() => void actions.reveal(diag.path)}>הצג בסייר</button>}</p>}
      {previewCleaned && <p role="status" className="text-[13px] text-green-300">שוחררו <Bidi mono>{formatBytes(previewCleaned.freed)}</Bidi> מ-<Bidi mono>{previewCleaned.projects}</Bidi> פרויקטים.</p>}
    </Card>
  );
}

export function Settings() {
  const { engine, hardware } = useApp();
  return (
    <div className="mx-auto max-w-4xl space-y-5 p-6">
      <header className="flex items-center justify-between">
        <h1 className="text-2xl font-bold">הגדרות</h1>
        <Button variant="ghost" onClick={() => nav.go("hub")}>חזרה</Button>
      </header>
      <AutoSetupCard />
      <Card className="space-y-3"><h2 className="font-semibold">בינה מלאכותית</h2><ModelPicker /></Card>
      <BudgetCard />
      <AppearanceCard />
      <EditorProfileForm />
      <ShortsLibrary />
      <IntelligenceSection />
      <AssetsStatus />
      <Diagnostics />
      <Card className="text-sm text-slate-400" data-testid="about">
        <div className="mb-1 font-semibold text-slate-200">אודות {APP_NAME}</div>
        <div className="mb-2">{COPYRIGHT}</div>
        מנוע: <Bidi mono>{engine.version ?? "—"}</Bidi> · זיכרון: <Bidi>{hardware?.memory_tier ?? "—"}</Bidi> · מעבד: <Bidi mono>{hardware?.asr_device ?? "—"}</Bidi>
        <div><Button variant="ghost" className="mt-2" onClick={() => void actions.restartEngine()}>הפעלה מחדש של המנוע</Button></div>
      </Card>
    </div>
  );
}
