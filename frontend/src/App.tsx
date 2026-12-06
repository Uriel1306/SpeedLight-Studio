import { useEffect } from "react";

import { Badge, Button } from "./components/common/ui";
import { Hub } from "./screens/Hub";
import { Processing } from "./screens/Processing";
import { Review } from "./screens/Review";
import { Settings } from "./screens/Settings";
import { Setup } from "./screens/Setup";
import { actions, bootstrap, nav, useApp } from "./stores/app";
import { codeText } from "./i18n/he";

export function App() {
  const { screen, engine, lastError, hardware } = useApp();
  useEffect(() => {
    let off: (() => void) | undefined;
    void bootstrap().then((f) => { off = f; });
    return () => off?.();
  }, []);
  return (
    <div className="flex h-full flex-col">
      <header className="flex items-center justify-between border-b border-ink-700 bg-ink-900 px-6 py-2">
        <button className="text-lg font-bold" onClick={() => nav.go("hub")}>PodcastStudio AI</button>
        <div className="flex items-center gap-3 text-sm">
          <Badge tone={engine.health === "ready" ? "ok" : engine.health === "down" ? "bad" : "warn"} testId="engine-badge">
            {engine.health === "ready" ? `מנוע פעיל${hardware ? ` · ${hardware.memory_tier}` : ""}` : engine.health === "down" ? "המנוע כבוי" : "המנוע עולה…"}
          </Badge>
          <Button variant="ghost" onClick={() => nav.go("settings")}>הגדרות</Button>
        </div>
      </header>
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
    </div>
  );
}
