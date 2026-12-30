import { useEffect } from "react";

import { Bidi } from "./components/common/ui";
import { Splash } from "./components/common/Splash";
import { ActiveTaskPill } from "./components/common/ActiveTaskPill";
import { BudgetPill } from "./components/common/BudgetPill";
import { GpuPill } from "./components/common/GpuPill";
import { OnboardingDialog, SetupWarning } from "./components/onboarding/OnboardingDialog";
import { ThemeToggle } from "./components/settings/AppearanceCard";
import { Hub } from "./screens/Hub";
import { NewProject } from "./screens/NewProject";
import { Processing } from "./screens/Processing";
import { Review } from "./screens/Review";
import { LearningHub } from "./screens/LearningHub";
import { Settings } from "./screens/Settings";
import { Setup } from "./screens/Setup";
import { actions, bootstrap, nav, resolveChoices, useApp, type Screen } from "./stores/app";
import { aiModeLabel } from "./stores/setup";
import { APP_NAME, COPYRIGHT, codeText } from "./i18n/he";

/** Three places only: the projects, the learning library and the settings. Pipeline stages are reached through a project, never through the top bar. */
const NAV: { id: "hub" | "learning" | "settings"; label: string }[] = [
  { id: "hub", label: "פרויקטים" },
  { id: "learning", label: "מאגר למידה" },
  { id: "settings", label: "הגדרות" },
];
const SCREEN_HE: Record<Screen, string> = { hub: "פרויקטים", new: "פרויקט חדש", setup: "הגדרת פרק", processing: "עיבוד", review: "תוצאות", settings: "הגדרות", learning: "מאגר למידה" };
const KEY_ALERT_CODES = new Set(["E_API_DAILY_QUOTA", "E_API_AUTH", "E_API_KEY_MISSING", "E_API_RATE_LIMIT", "E_BUDGET_CAP_REACHED"]);
const SEVERE_ALERT_CODES = new Set(["E_API_DAILY_QUOTA", "E_API_AUTH", "E_API_KEY_MISSING"]);
const MODE_TAG: Record<string, string> = { http: "שרת מקומי", tauri: "דסקטופ" };
const lastSegment = (p: string) => p.split(/[\\/]/).filter(Boolean).pop() ?? p;

/** Always-visible truth about the engine link: green only while a live check says the engine answers. */
function EnginePill() {
  const { engine, hardware } = useApp();
  const up = engine.health === "ready";
  const starting = engine.health === "starting";
  const tag = engine.mode ? MODE_TAG[engine.mode] : undefined;
  const tone = up ? "bg-green-500/10 text-green-300 ring-green-400/20" : starting ? "bg-yellow-500/10 text-yellow-300 ring-yellow-400/20" : "bg-red-500/10 text-red-300 ring-red-400/25";
  return (
    <div className="flex items-center gap-1.5">
      <span data-testid="engine-badge" className={`inline-flex h-6 items-center gap-1.5 rounded-full px-2.5 text-[12px] font-medium ring-1 ring-inset ${tone}`}>
        {up ? "🟢 מנוע מחובר" : starting ? "🟡 מתחבר…" : "🔴 מנוע מנותק"}
        {up && tag && <span className="text-[11px] font-normal text-green-400/80">· {tag}{hardware ? <> · <Bidi mono>{hardware.memory_tier}</Bidi></> : null}</span>}
        {!up && !starting && engine.reason && engine.reason !== "unreachable" && engine.reason !== "no_engine" && <span className="text-[11px] font-normal">· <Bidi mono>{engine.reason}</Bidi></span>}
      </span>
      <button aria-label="רענן חיבור" title="רענן / התחבר מחדש" data-testid="engine-refresh"
              className="h-6 rounded-md bg-ink-800 px-1.5 text-[12px] shadow-hair hover:bg-ink-750" onClick={() => void actions.refresh()}>🔄</button>
      {engine.health === "down" && (
        <button className="h-6 rounded-md bg-ink-800 px-2 text-[12px] shadow-hair hover:bg-ink-750" onClick={() => void actions.reconnect()}>התחבר מחדש</button>
      )}
    </div>
  );
}

function TopBar() {
  const { screen, workspace, projects, currentDir } = useApp();
  const project = screen === "hub" || screen === "settings" || screen === "learning" || screen === "new" ? undefined : projects.find((p) => p.dir === currentDir);
  const navActive = screen === "settings" || screen === "learning" ? screen : "hub";
  return (
    <header data-testid="top-bar" className="relative z-10 flex h-11 shrink-0 items-center gap-5 bg-ink-900 px-4 shadow-elev-1">
      <button className="flex items-center gap-2 text-[14px] font-semibold text-slate-100" onClick={() => nav.go("hub")}>
        <svg aria-hidden="true" width="18" height="18" viewBox="0 0 18 18"><circle cx="9" cy="9" r="8" fill="none" stroke="#5B9BFF" strokeWidth="1.5" /><path d="M7 5.5 L12.5 9 L7 12.5 Z" fill="#E6F0FF" /></svg>
        {APP_NAME}
      </button>
      <nav aria-label="ניווט ראשי" className="flex h-full items-center gap-1">
        {NAV.map((t) => (
          <button key={t.id} aria-current={navActive === t.id ? "page" : undefined} onClick={() => nav.go(t.id)}
                  className={`h-7 rounded-md px-3 text-[13px] ${navActive === t.id ? "bg-white/[0.07] text-slate-100 shadow-hair" : "text-slate-400 hover:bg-white/[0.04] hover:text-slate-200"}`}>
            {t.label}
          </button>
        ))}
      </nav>
      <ol data-testid="breadcrumb" aria-label="מיקום נוכחי" className="flex min-w-0 flex-1 items-center gap-1.5 truncate text-[12px] text-slate-500">
        <li className="truncate">{workspace.path ? <Bidi mono>{lastSegment(workspace.path)}</Bidi> : "אין תיקיית עבודה"}</li>
        {project && <li className="truncate before:me-1.5 before:text-slate-600 before:content-['‹']"><Bidi>{project.display_name}</Bidi></li>}
        <li className="truncate text-slate-300 before:me-1.5 before:text-slate-600 before:content-['‹']">{SCREEN_HE[screen]}</li>
      </ol>
      <SetupWarning />
      <ActiveTaskPill />
      <ThemeToggle />
      <BudgetPill />
      <GpuPill />
      <EnginePill />
    </header>
  );
}

function StatusBar() {
  const { workspace, choices, budget, job } = useApp();
  const ai = aiModeLabel(resolveChoices(choices));
  const active = budget?.active_model ?? job.autoModel;        // the model actually in use right now, not the saved default
  return (
    <footer data-testid="app-footer" className="flex h-7 shrink-0 items-center justify-between gap-4 border-t border-white/[0.05] bg-ink-900 px-4 text-[11px] text-slate-500">
      <span className="flex min-w-0 items-center gap-1.5 truncate" data-testid="status-workspace">
        <span>תיקיית עבודה:</span>{workspace.path ? <Bidi mono>{workspace.path}</Bidi> : <span>לא נבחרה</span>}
      </span>
      <span data-testid="status-ai" className="shrink-0">{ai.kind === "model" ? <>מודל: <Bidi mono>{ai.text}</Bidi></> : <>{ai.text}{ai.kind === "free" && active && <> · <Bidi mono>{active}</Bidi></>}</>}</span>
      <span className="shrink-0">{COPYRIGHT}</span>
      <bdi data-testid="status-version" dir="ltr" className="shrink-0 font-mono text-[10px] text-slate-600">v{__APP_VERSION__} · {__BUILD_DATE__}</bdi>
    </footer>
  );
}

export function App({ splash = true }: { splash?: boolean }) {
  const { screen, engine, lastError, job, jobDir, intel, autoSetup } = useApp();
  useEffect(() => {
    let off: (() => void) | undefined;
    void bootstrap().then((f) => { off = f; });
    return () => off?.();
  }, []);
  const mode = engine.mode;
  const inlineErrorShown = Boolean(
    lastError && (
      screen === "processing"
      || (screen === "learning" && !intel.running && intel.error?.code === lastError.code)
      || (screen === "settings" && ((!intel.running && intel.error?.code === lastError.code) || (!autoSetup.running && autoSetup.error?.code === lastError.code)))
    ),
  );
  const severeToast = Boolean(lastError && (SEVERE_ALERT_CODES.has(lastError.code) || (job.status === "failed" && job.error?.code === lastError.code)));
  return (
    <div className="flex h-full flex-col">
      {splash && <Splash />}
      <TopBar />
      {mode === "http" && <p data-testid="dev-banner" className="border-b border-white/[0.05] bg-ink-900/60 px-3 py-0.5 text-center text-[11px] text-sky-300/80">מצב פיתוח בדפדפן: מחובר למנוע המקומי (<Bidi mono>127.0.0.1:8765</Bidi>)</p>}
      {mode === "mock" && (
        <p data-testid="dev-banner" role="alert" className="border-b border-yellow-900 bg-yellow-950 px-3 py-0.5 text-center text-[11px] text-yellow-200">
          מצב פיתוח בדפדפן: שרת הפיתוח המקומי כבוי, הממשק עובד בלי מנוע. להפעלה: <Bidi mono>python -m podcast_engine dev-server --port 8765</Bidi>, ואז «התחבר מחדש».
        </p>
      )}
      {lastError && lastError.code !== "E_CANCELLED" && !inlineErrorShown && (
        <div role="alert" data-testid="toast"
             className={`flex flex-wrap items-center justify-between gap-2 border-b px-3 py-1.5 text-[12px] ${severeToast ? "border-red-700 bg-red-950/90 text-red-100" : "border-yellow-900 bg-yellow-950 text-yellow-100"}`}>
          <span>{lastError.he_message || codeText(lastError.code)}</span>
          <span className="flex items-center gap-2">
            {KEY_ALERT_CODES.has(lastError.code) && screen !== "settings" && (
              <button type="button" className="rounded bg-white/10 px-2 py-0.5 font-medium hover:bg-white/20"
                      onClick={() => { actions.dismissError(); nav.go("settings"); }}>הגדרות מפתח API</button>
            )}
            {job.status === "failed" && jobDir && (
              <button type="button" className="rounded bg-white/10 px-2 py-0.5 font-medium hover:bg-white/20"
                      onClick={() => { actions.dismissError(); nav.watchJob(); }}>צפה בעיבוד</button>
            )}
            <button type="button" className="px-2" aria-label="סגירת ההודעה" onClick={() => actions.dismissError()}>✕</button>
          </span>
        </div>
      )}
      <main key={screen} className="anim-in flex-1 overflow-auto">
        {screen === "hub" && <Hub />}
        {screen === "new" && <NewProject />}
        {screen === "setup" && <Setup />}
        {screen === "processing" && <Processing />}
        {screen === "review" && <Review />}
        {screen === "settings" && <Settings />}
        {screen === "learning" && <LearningHub />}
      </main>
      <StatusBar />
      <OnboardingDialog />
    </div>
  );
}
