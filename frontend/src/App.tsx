import { useEffect } from "react";

import { Bidi } from "./components/common/ui";
import { Hub } from "./screens/Hub";
import { Processing } from "./screens/Processing";
import { Review } from "./screens/Review";
import { Settings } from "./screens/Settings";
import { Setup } from "./screens/Setup";
import { actions, bootstrap, nav, useApp, type Screen } from "./stores/app";
import { aiModeLabel } from "./stores/setup";
import { APP_NAME, COPYRIGHT, codeText } from "./i18n/he";

const TABS: { id: Screen; label: string }[] = [
  { id: "hub", label: "פרויקטים" },
  { id: "setup", label: "הגדרת פרק" },
  { id: "processing", label: "עיבוד" },
  { id: "review", label: "סקירה" },
  { id: "settings", label: "הגדרות" },
];
const MODE_TAG: Record<string, string> = { http: "שרת מקומי", tauri: "דסקטופ" };
const lastSegment = (p: string) => p.split(/[\\/]/).filter(Boolean).pop() ?? p;

/** Always-visible truth about the engine link: green only while a live check says the engine answers. */
function EnginePill() {
  const { engine, hardware } = useApp();
  const up = engine.health === "ready";
  const starting = engine.health === "starting";
  const tag = engine.mode ? MODE_TAG[engine.mode] : undefined;
  const tone = up ? "border-green-900 bg-green-950 text-green-300" : starting ? "border-yellow-900 bg-yellow-950 text-yellow-300" : "border-red-900 bg-red-950 text-red-300";
  return (
    <div className="flex items-center gap-1.5">
      <span data-testid="engine-badge" className={`inline-flex h-6 items-center gap-1.5 rounded-[3px] border px-2 text-[12px] font-medium ${tone}`}>
        {up ? "🟢 מנוע מחובר" : starting ? "🟡 מתחבר…" : "🔴 מנוע מנותק"}
        {up && tag && <span className="text-[11px] font-normal text-green-400/80">· {tag}{hardware ? <> · <Bidi mono>{hardware.memory_tier}</Bidi></> : null}</span>}
        {!up && !starting && engine.reason && engine.reason !== "unreachable" && engine.reason !== "no_engine" && <span className="text-[11px] font-normal">· <Bidi mono>{engine.reason}</Bidi></span>}
      </span>
      {engine.health === "down" && (
        <button className="h-6 rounded-[3px] border border-ink-700 bg-ink-800 px-2 text-[12px] hover:bg-ink-750" onClick={() => void actions.reconnect()}>התחבר מחדש</button>
      )}
    </div>
  );
}

function TopBar() {
  const { screen, workspace, projects, currentDir, job, jobDir, review } = useApp();
  const project = projects.find((p) => p.dir === currentDir);
  const enabled: Record<Screen, boolean> = {
    hub: true,
    settings: true,
    setup: Boolean(currentDir),
    processing: Boolean(jobDir) || job.status !== "idle",
    review: Boolean(currentDir) && (review !== null || project?.stage === "awaiting_review" || job.status === "awaiting_review" || Boolean(project?.outputs.some((o) => o.kind === "master"))),
  };
  return (
    <header data-testid="top-bar" className="flex h-11 shrink-0 items-center gap-4 border-b border-ink-700 bg-ink-900 px-3">
      <button className="flex items-center gap-2 text-[14px] font-bold text-slate-100" onClick={() => nav.go("hub")}>
        <span aria-hidden="true" className="inline-block h-4 w-1 bg-brand-500" />{APP_NAME}
      </button>
      <nav aria-label="ניווט ראשי" className="flex h-full items-stretch">
        {TABS.map((t) => (
          <button key={t.id} disabled={!enabled[t.id]} aria-current={screen === t.id ? "page" : undefined} onClick={() => nav.go(t.id)}
                  className={`border-b-2 px-3 text-[13px] disabled:cursor-not-allowed disabled:opacity-30 ${screen === t.id ? "border-brand-500 text-slate-100" : "border-transparent text-slate-400 hover:bg-ink-800 hover:text-slate-200"}`}>
            {t.label}
          </button>
        ))}
      </nav>
      <ol data-testid="breadcrumb" aria-label="מיקום נוכחי" className="flex min-w-0 flex-1 items-center gap-1.5 truncate text-[12px] text-slate-500">
        <li className="truncate">{workspace.path ? <Bidi mono>{lastSegment(workspace.path)}</Bidi> : "אין תיקיית עבודה"}</li>
        {project && <li className="truncate before:content-['‹'] before:me-1.5"><Bidi>{project.display_name}</Bidi></li>}
        <li className="truncate text-slate-300 before:content-['‹'] before:me-1.5">{TABS.find((t) => t.id === screen)?.label}</li>
      </ol>
      <EnginePill />
    </header>
  );
}

function StatusBar() {
  const { workspace, choices } = useApp();
  const ai = aiModeLabel(choices);
  return (
    <footer data-testid="app-footer" className="flex h-7 shrink-0 items-center justify-between gap-4 border-t border-ink-700 bg-ink-900 px-3 text-[11px] text-slate-500">
      <span className="flex min-w-0 items-center gap-1.5 truncate" data-testid="status-workspace">
        <span>תיקיית עבודה:</span>{workspace.path ? <Bidi mono>{workspace.path}</Bidi> : <span>לא נבחרה</span>}
      </span>
      <span data-testid="status-ai" className="shrink-0">{ai.kind === "model" ? <>מודל: <Bidi mono>{ai.text}</Bidi></> : ai.text}</span>
      <span className="shrink-0">{COPYRIGHT}</span>
    </footer>
  );
}

export function App() {
  const { screen, engine, lastError } = useApp();
  useEffect(() => {
    let off: (() => void) | undefined;
    void bootstrap().then((f) => { off = f; });
    return () => off?.();
  }, []);
  const mode = engine.mode;
  return (
    <div className="flex h-full flex-col bg-ink-950">
      <TopBar />
      {mode === "http" && <p data-testid="dev-banner" className="border-b border-ink-700 bg-ink-900 px-3 py-0.5 text-center text-[11px] text-sky-300">מצב פיתוח בדפדפן: מחובר למנוע המקומי (<Bidi mono>127.0.0.1:8765</Bidi>)</p>}
      {mode === "mock" && (
        <p data-testid="dev-banner" role="alert" className="border-b border-yellow-900 bg-yellow-950 px-3 py-0.5 text-center text-[11px] text-yellow-200">
          מצב פיתוח בדפדפן: שרת הפיתוח המקומי כבוי, הממשק עובד בלי מנוע. להפעלה: <Bidi mono>python -m podcast_engine dev-server --port 8765</Bidi>, ואז «התחבר מחדש».
        </p>
      )}
      {lastError && lastError.code !== "E_CANCELLED" && screen !== "processing" && (
        <p role="alert" data-testid="toast" className="flex items-center justify-between border-b border-yellow-900 bg-yellow-950 px-3 py-1 text-[12px] text-yellow-100">
          <span>{lastError.he_message || codeText(lastError.code)}</span>
          <button className="px-2" aria-label="סגירת ההודעה" onClick={() => actions.dismissError()}>✕</button>
        </p>
      )}
      <main className="flex-1 overflow-auto">
        {screen === "hub" && <Hub />}
        {screen === "setup" && <Setup />}
        {screen === "processing" && <Processing />}
        {screen === "review" && <Review />}
        {screen === "settings" && <Settings />}
      </main>
      <StatusBar />
    </div>
  );
}
