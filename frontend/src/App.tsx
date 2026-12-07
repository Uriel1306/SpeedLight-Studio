import { useEffect, useState } from "react";

import { Badge, Bidi, Button } from "./components/common/ui";
import { bridgeMode } from "./lib/tauriBridge";
import { getBridge } from "./engine";
import { Hub } from "./screens/Hub";
import { Processing } from "./screens/Processing";
import { Review } from "./screens/Review";
import { Settings } from "./screens/Settings";
import { Setup } from "./screens/Setup";
import { actions, bootstrap, nav, useApp } from "./stores/app";
import { APP_NAME, COPYRIGHT, codeText } from "./i18n/he";

export function App() {
  const { screen, engine, lastError, hardware } = useApp();
  const [mode, setMode] = useState<string>("injected");
  useEffect(() => { void getBridge().then(() => setMode(bridgeMode())); }, []);
  useEffect(() => {
    let off: (() => void) | undefined;
    void bootstrap().then((f) => { off = f; });
    return () => off?.();
  }, []);
  return (
    <div className="flex h-full flex-col">
      <header className="flex items-center justify-between border-b border-ink-700 bg-ink-900 px-6 py-2">
        <button className="text-lg font-bold" onClick={() => nav.go("hub")}>{APP_NAME}</button>
        <div className="flex items-center gap-3 text-sm">
          <Badge tone={engine.health === "ready" ? "ok" : engine.health === "down" ? "bad" : "warn"} testId="engine-badge">
            {engine.health === "ready" ? `מנוע פעיל${hardware ? ` · ${hardware.memory_tier}` : ""}` : engine.health === "down" ? "המנוע כבוי" : "המנוע עולה…"}
          </Badge>
          <Button variant="ghost" onClick={() => nav.go("settings")}>הגדרות</Button>
        </div>
      </header>
      {mode === "http" && <p data-testid="dev-banner" className="bg-sky-900/60 px-6 py-1 text-center text-xs">מצב פיתוח בדפדפן: מחובר למנוע המקומי (<Bidi mono>127.0.0.1:8765</Bidi>)</p>}
      {mode === "mock" && (
        <p data-testid="dev-banner" role="alert" className="bg-yellow-900/60 px-6 py-1 text-center text-xs">
          מצב פיתוח בדפדפן: שרת הפיתוח המקומי כבוי, הממשק עובד בלי מנוע. להפעלה: <Bidi mono>python -m podcast_engine dev-server --port 8765</Bidi>
        </p>
      )}
      {engine.health === "down" && screen !== "processing" && (
        <div role="alert" className="flex items-center justify-between bg-red-900/60 px-6 py-2 text-sm">
          <span>המנוע לא פועל{engine.reason ? ` (${engine.reason})` : ""}. הפעילו מחדש כדי להמשיך.</span>
          <button className="underline" onClick={() => void actions.restartEngine()}>הפעלה מחדש</button>
        </div>
      )}
      {lastError && lastError.code !== "E_CANCELLED" && screen !== "processing" && (
        <p role="alert" data-testid="toast" className="flex items-center justify-between bg-yellow-900/50 px-6 py-1 text-sm text-yellow-100">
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
      <footer data-testid="app-footer" className="border-t border-ink-700 bg-ink-900 px-6 py-1 text-center text-[11px] text-slate-500">{COPYRIGHT}</footer>
    </div>
  );
}
