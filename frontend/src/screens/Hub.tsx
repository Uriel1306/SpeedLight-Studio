import { useState } from "react";

import { OutputPlayer, type PlayTarget } from "../components/hub/OutputPlayer";
import { ProjectCard } from "../components/hub/ProjectCard";
import { ReadOnlyFileViewer } from "../components/hub/ReadOnlyFileViewer";
import { Bidi, Button, Card } from "../components/common/ui";
import { APP_NAME, formatBytes } from "../i18n/he";
import { actions, useApp } from "../stores/app";

export function Hub() {
  const { workspace, projects, lastCleaned } = useApp();
  const [name, setName] = useState("");
  const [manual, setManual] = useState("");
  const [playing, setPlaying] = useState<PlayTarget | null>(null);
  return (
    <div className="mx-auto max-w-6xl space-y-6 p-6">
      <Card className="flex flex-wrap items-center gap-3">
        <div className="flex-1">
          <div className="text-sm text-slate-400">תיקיית עבודה</div>
          <div className="font-medium">{workspace.path ? <Bidi mono>{workspace.path}</Bidi> : "לא נבחרה תיקיית עבודה"}</div>
        </div>
        <Button onClick={() => void actions.pickWorkspace()}>{workspace.path ? "החלפת תיקייה" : "בחירת תיקיית עבודה"}</Button>
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (manual.trim()) void actions.connect(manual.trim()); }}>
          <input aria-label="נתיב תיקיית עבודה" dir="ltr" value={manual} onChange={(e) => setManual(e.target.value)} placeholder={"C:\\Podcasts"}
                 className="w-56 rounded-[4px] border border-ink-700 bg-ink-950 px-3 py-2 text-sm" />
          <Button variant="ghost" type="submit">חיבור</Button>
        </form>
      </Card>
      {lastCleaned && <p role="status" className="text-sm text-green-300">שוחררו <Bidi mono>{formatBytes(lastCleaned.freed)}</Bidi> של קבצי ביניים. התמלול והתוצרים נשמרו.</p>}
      {workspace.cloudSync && <p role="alert" className="rounded-[4px] border border-yellow-700 bg-yellow-950 p-3 text-sm text-yellow-200">תיקיית העבודה נמצאת בתוך תיקייה מסונכרנת ({workspace.cloudSync}). סנכרון בזמן עיבוד עלול לפגום בקבצים גדולים. מומלץ לבחור תיקייה מקומית או להשהות את הסנכרון.</p>}
      {workspace.path && (
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (name.trim()) { void actions.createProject(name.trim()); setName(""); } }}>
          <input aria-label="שם פרויקט חדש" value={name} onChange={(e) => setName(e.target.value)} placeholder="שם הפרק, למשל: פרק 81"
                 className="flex-1 rounded-[4px] border border-ink-700 bg-ink-950 px-3 py-2" />
          <Button type="submit" disabled={!name.trim()}>פרויקט חדש</Button>
        </form>
      )}
      {playing && <OutputPlayer target={playing} onClose={() => setPlaying(null)} />}
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {projects.map((p) => <ProjectCard key={p.dir} p={p} onPlay={setPlaying} />)}
      </div>
      {!workspace.path && <p data-testid="welcome" className="text-slate-300">ברוכים הבאים ל{APP_NAME}. בחרו תיקיית עבודה כדי להתחיל.</p>}
      {workspace.path && projects.length === 0 && <p className="text-slate-400">אין פרויקטים בתיקייה. צרו פרויקט חדש והעתיקו אליו את קובץ הווידאו.</p>}
      <ReadOnlyFileViewer />
    </div>
  );
}
