import { useState } from "react";

import { OutputPlayer, type PlayTarget } from "../components/hub/OutputPlayer";
import { ProjectCard } from "../components/hub/ProjectCard";
import { ReadOnlyFileViewer } from "../components/hub/ReadOnlyFileViewer";
import { Bidi, Button, Loading, Skeleton } from "../components/common/ui";
import { APP_NAME, formatBytes } from "../i18n/he";
import { actions, cleanWorkspacePath, nav, storage, useApp } from "../stores/app";

const DISMISSED_CLOUD_KEY = "ps.dismissedCloudSync";

function readDismissed(): string[] {
  try {
    const raw = JSON.parse(storage().getItem(DISMISSED_CLOUD_KEY) || "[]");
    return Array.isArray(raw) ? raw.filter((x): x is string => typeof x === "string") : [];
  } catch {
    return [];
  }
}

function CardSkeleton() {
  return (
    <div className="media-card overflow-hidden">
      <Skeleton className="aspect-video !rounded-none" />
      <div className="space-y-3 p-4"><Skeleton className="h-4 w-2/3" /><Skeleton className="h-7 w-1/2" /><Skeleton className="h-3 w-1/3" /></div>
    </div>
  );
}

export function Hub() {
  const { workspace, projects, projectsLoaded, lastCleaned, engine } = useApp();
  const [manual, setManual] = useState("");
  const [playing, setPlaying] = useState<PlayTarget | null>(null);
  const [dismissed, setDismissed] = useState<string[]>(readDismissed);
  const showCloudNotice = Boolean(workspace.cloudSync && workspace.path && !dismissed.includes(workspace.path));
  const dismissCloudNotice = () => {
    const p = workspace.path;
    if (!p) return;
    const next = [...new Set([...dismissed, p])];
    setDismissed(next);
    try {
      storage().setItem(DISMISSED_CLOUD_KEY, JSON.stringify(next));
    } catch {
      /* ignore storage failure */
    }
  };
  const loading = Boolean(workspace.path) && !projectsLoaded && engine.health !== "down";
  const sorted = [...projects].sort((a, b) => (b.created_at ?? "").localeCompare(a.created_at ?? ""));
  return (
    <div className="mx-auto max-w-7xl space-y-6 p-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div className="flex flex-wrap items-center gap-4">
          <Button glow className="!px-4 !py-2 text-[14px]" disabled={!workspace.path} onClick={() => nav.go("new")}>+ פתיחת פרויקט חדש</Button>
          <div>
            <h1 className="text-[22px] font-semibold">פרויקטים</h1>
            <p className="text-[12px] text-slate-500">{workspace.path ? <>תיקיית עבודה: <Bidi mono>{workspace.path}</Bidi></> : "לא נבחרה תיקיית עבודה"}</p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="ghost" onClick={() => void actions.pickWorkspace()}>{workspace.path ? "החלפת תיקייה" : "בחירת תיקיית עבודה"}</Button>
          <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); const p = cleanWorkspacePath(manual); if (p) void actions.connect(p); }}>
            <input aria-label="נתיב תיקיית עבודה" dir="ltr" value={manual} onChange={(e) => setManual(e.target.value)} placeholder={"C:\\Podcasts"}
                   className="w-52 px-2.5 py-1.5 text-[12px]" />
            <Button variant="ghost" type="submit">חיבור</Button>
          </form>
        </div>
      </header>
      {lastCleaned && <p role="status" className="text-sm text-green-300">שוחררו <Bidi mono>{formatBytes(lastCleaned.freed)}</Bidi> של קבצי ביניים. התמלול והתוצרים נשמרו.</p>}
      {showCloudNotice && (
        <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-yellow-500/10 p-3 text-sm text-yellow-200 ring-1 ring-inset ring-yellow-400/20">
          <p>תיקיית העבודה נמצאת תחת <Bidi>{workspace.cloudSync}</Bidi>. ניתן לעבוד כרגיל — אם סנכרון הענן פעיל, מומלץ להשהות אותו בזמן עיבוד קבצי וידאו גדולים.</p>
          <Button variant="ghost" aria-label="הסתר התראה" onClick={dismissCloudNotice}>הבנתי</Button>
        </div>
      )}
      {playing && <OutputPlayer target={playing} onClose={() => setPlaying(null)} />}
      {loading ? (
        <Loading label="טוען פרויקטים">
          <div data-testid="projects-skeleton" className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">{[0, 1, 2].map((i) => <CardSkeleton key={i} />)}</div>
        </Loading>
      ) : (
        <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
          {sorted.map((p) => <ProjectCard key={p.dir} p={p} onPlay={setPlaying} />)}
        </div>
      )}
      {!workspace.path && (
        <div data-testid="welcome" className="surface mx-auto max-w-xl space-y-3 p-8 text-center">
          <p className="text-[18px] font-semibold text-slate-100">ברוכים הבאים ל{APP_NAME}</p>
          <p className="text-slate-400">בחרו תיקיית עבודה כדי להתחיל. כל פרויקט יישמר בתיקייה משלו בתוכה.</p>
        </div>
      )}
      {workspace.path && !loading && projects.length === 0 && (
        <div className="surface mx-auto max-w-xl space-y-2 p-8 text-center">
          <p className="text-[15px] font-semibold text-slate-100">אין עדיין פרויקטים בתיקייה</p>
          <p className="text-slate-400">לחצו על «פתיחת פרויקט חדש», בחרו את קובץ הווידאו, והעורכת תעשה את השאר.</p>
        </div>
      )}
      <ReadOnlyFileViewer />
    </div>
  );
}
