import { useEffect, useState } from "react";

import { Badge, Bidi, Button, Card } from "../components/common/ui";
import { EditorProfileForm } from "../components/settings/EditorProfileForm";
import { ShortsLibrary } from "../components/settings/ShortsLibrary";
import { ModelPicker } from "../components/settings/ModelPicker";
import { APP_NAME, COPYRIGHT } from "../i18n/he";
import { actions, nav, useApp } from "../stores/app";

type Which = "persona" | "assets";

function YamlEditor({ which }: { which: Which }) {
  const { persona, assets, editor } = useApp();
  const doc = which === "persona" ? persona : assets;
  const [text, setText] = useState("");
  const [saved, setSaved] = useState(false);
  useEffect(() => {
    void actions.send({ type: which === "persona" ? "get_persona" : "get_assets_map", scope: "app" } as never);
  }, [which]);
  useEffect(() => { if (doc) setText(doc.yaml_text); }, [doc]);
  useEffect(() => {
    if (which !== "persona" || !text) return;
    const t = setTimeout(() => void actions.send({ type: "validate_persona", yaml_text: text } as never), 400);
    return () => clearTimeout(t);
  }, [text, which]);
  const errors = which === "persona" ? editor.personaErrors : (assets?.errors ?? []);
  const ok = which === "persona" ? editor.personaOk !== false : errors.length === 0;
  return (
    <Card className="space-y-2">
      <div className="flex items-center justify-between">
        <h2 className="font-semibold">{which === "persona" ? "פרסונה עריכתית (YAML)" : "מפת נכסים (YAML)"}</h2>
        {doc?.is_default && <Badge>ברירת מחדל</Badge>}
      </div>
      <textarea aria-label={which === "persona" ? "עורך פרסונה" : "עורך מפת נכסים"} dir="ltr" value={text} onChange={(e) => { setText(e.target.value); setSaved(false); }}
                className="h-72 w-full rounded-lg border border-ink-700 bg-ink-950 p-3 font-mono text-sm" spellCheck={false} />
      {errors.length > 0 && (
        <ul data-testid={`${which}-errors`} className="space-y-1 text-sm text-red-300">
          {errors.map((e, i) => <li key={i}><Bidi mono>{(e as { path?: string }).path ?? ""}</Bidi> {(e as { message?: string }).message ?? JSON.stringify(e)}</li>)}
        </ul>
      )}
      <div className="flex items-center gap-3">
        <Button disabled={!ok || !text} onClick={() => { void actions.send({ type: which === "persona" ? "save_persona" : "save_assets_map", scope: "app", yaml_text: text } as never); setSaved(true); }}>שמירה</Button>
        {saved && editor.saved && <span role="status" className="text-sm text-green-300">נשמר</span>}
      </div>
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
      <Card className="space-y-3"><h2 className="font-semibold">בינה מלאכותית</h2><ModelPicker /></Card>
      <EditorProfileForm />
      <ShortsLibrary />
      <YamlEditor which="persona" />
      <YamlEditor which="assets" />
      <Card className="text-sm text-slate-400" data-testid="about">
        <div className="mb-1 font-semibold text-slate-200">אודות {APP_NAME}</div>
        <div className="mb-2">{COPYRIGHT}</div>
        מנוע: <Bidi mono>{engine.version ?? "—"}</Bidi> · זיכרון: <Bidi>{hardware?.memory_tier ?? "—"}</Bidi> · מעבד: <Bidi mono>{hardware?.asr_device ?? "—"}</Bidi>
        <div><Button variant="ghost" className="mt-2" onClick={() => void actions.restartEngine()}>הפעלה מחדש של המנוע</Button></div>
      </Card>
    </div>
  );
}
