import { useEffect, useState } from "react";

import * as engine from "../../engine";
import { Badge, Bidi, Button, Card } from "../common/ui";
import { OutputPlayer } from "../hub/OutputPlayer";
import { actions, useApp } from "../../stores/app";

type Item = Record<string, any>;   // eslint-disable-line @typescript-eslint/no-explicit-any
const lines = (s: string) => s.split("\n").map((x) => x.trim()).filter(Boolean);
const stars = (n: number) => "★".repeat(n) + "☆".repeat(5 - n);

function Stars({ value, onChange, label }: { value: number; onChange: (n: number) => void; label: string }) {
  return (
    <div role="radiogroup" aria-label={label} className="flex gap-0.5">
      {[1, 2, 3, 4, 5].map((n) => (
        <button key={n} type="button" role="radio" aria-checked={value === n} aria-label={`${n} כוכבים, ${label}`} onClick={() => onChange(n)}
                className={`rounded px-0.5 text-lg leading-none ${n <= value ? "text-yellow-300" : "text-slate-600 hover:text-slate-400"}`}>★</button>
      ))}
    </div>
  );
}

const clock = (sec: number) => `${Math.floor(sec / 60)}:${String(Math.floor(sec % 60)).padStart(2, "0")}`;

function LibraryCard({ it, dir, onPlay }: { it: Item; dir: string; onPlay: (path: string, label: string) => void }) {
  const [name, setName] = useState<string>(it.display_name);
  const [reason, setReason] = useState<string>(it.reason ?? "");
  useEffect(() => { setName(it.display_name); setReason(it.reason ?? ""); }, [it]);
  const update = (fields: Record<string, unknown>) => void actions.send({ type: "update_short_example", short_id: it.id, fields } as never);
  const field = "w-full rounded-md border border-ink-700 bg-ink-950 p-1.5 text-sm";
  return (
    <article data-testid={`lib-${it.id}`} className="space-y-2 rounded-lg border border-ink-700 bg-ink-800 p-3">
      <div className="flex items-center gap-2">
        <input aria-label={`שם ${it.id}`} className={field} value={name} maxLength={80} onChange={(e) => setName(e.target.value)}
               onBlur={() => name.trim() && name !== it.display_name && update({ display_name: name })} />
        <Badge tone={it.rating >= 4 ? "ok" : it.rating <= 2 ? "warn" : "neutral"}><span aria-label={`דירוג ${it.rating} מתוך 5`}>{stars(it.rating)}</span></Badge>
      </div>
      <div className="flex flex-wrap items-center gap-2 text-xs text-slate-400">
        <Bidi mono>{it.id}</Bidi><Bidi mono>{clock(it.duration_sec ?? 0)}</Bidi>
        {it.platform && it.platform !== "local" && <Bidi>{it.platform}</Bidi>}
      </div>
      {it.hook && <p className="text-sm text-slate-300">פתיח: ״{it.hook}״</p>}
      <Stars label={`דירוג ${it.id}`} value={it.rating} onChange={(n) => n !== it.rating && update({ rating: n })} />
      <label className="block text-xs text-slate-400">הסבר קצר: למה הדירוג הזה
        <textarea aria-label={`סיבה ${it.id}`} rows={2} className={`${field} mt-1`} value={reason} onChange={(e) => setReason(e.target.value)}
                  onBlur={() => reason !== (it.reason ?? "") && update({ reason })} />
      </label>
      <div className="flex flex-wrap gap-2">
        <Button variant="ghost" aria-label={`נגן ${it.id}`} onClick={() => onPlay(`${dir}/${it.id}/video.mp4`.replace(/\\/g, "/"), name)}>▶ תצוגה מקדימה</Button>
        <Button variant="danger" aria-label={`מחיקה ${it.id}`} onClick={() => { if (window.confirm("למחוק את השורט מהספרייה?")) void actions.send({ type: "delete_short_example", short_id: it.id } as never); }}>מחיקה</Button>
      </div>
    </article>
  );
}

/** One global library, used by every project: the editor teaches the AI her taste once. */
export function ShortsLibrary() {
  const { library, libImport, persona } = useApp();
  const [text, setText] = useState("");
  const [name, setName] = useState("");
  const [rating, setRating] = useState(5);
  const [reason, setReason] = useState("");
  const [ai, setAi] = useState(false);
  const [play, setPlay] = useState<{ path: string; label: string } | null>(null);
  const [added, setAdded] = useState(false);
  useEffect(() => { void actions.send({ type: "list_short_examples" } as never); }, []);
  const sources = lines(text);
  const run = () => {
    void actions.send({ type: "import_short_examples", analyze_with_ai: ai,
      items: sources.map((s) => ({ source: s, rating, ...(sources.length === 1 && name.trim() ? { display_name: name.trim() } : {}), ...(sources.length === 1 && reason.trim() ? { reason: reason.trim() } : {}) })) } as never);
    setText(""); setName(""); setReason(""); setAdded(false);
  };
  const pick = async () => {
    const picked = await engine.invokeNative<string[] | null>("pick_videos").catch(() => null);
    if (picked?.length) setText((t) => [...lines(t), ...picked].join("\n"));
  };
  const rules = libImport.done?.suggested_rules ?? [];
  const addRules = () => {
    const cur = ((persona as { parsed?: { shorts?: { hook_rules?: string[] } } } | null)?.parsed?.shorts?.hook_rules) ?? [];
    void actions.send({ type: "patch_persona", scope: "app", fields: { "shorts.hook_rules": [...new Set([...cur, ...rules])] } } as never);
    setAdded(true);
  };
  return (
    <Card className="space-y-3" data-testid="shorts-library">
      <h2 className="font-semibold">ספריית שורטס (משותפת לכל הפרויקטים)</h2>
      <p className="text-sm text-slate-400">הדביקו קישורי TikTok / Reels / Shorts או בחרו קובצי MP4, וסמנו אם השורט טוב או פחות. הספרייה נשמרת קבוע ומשפיעה על כל הפרויקטים.</p>
      <textarea aria-label="קישורים או נתיבי קבצים" dir="ltr" rows={3} className="w-full rounded-md border border-ink-700 bg-ink-950 p-2 font-mono text-sm"
                placeholder="הדביקו קישור או נתיב קובץ (שורה לכל שורט)" value={text} onChange={(e) => setText(e.target.value)} spellCheck={false} />
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <input aria-label="שם לשורט (אופציונלי)" className="w-56 rounded-md border border-ink-700 bg-ink-950 p-1.5" placeholder="שם לשורט (אופציונלי)"
               value={name} onChange={(e) => setName(e.target.value)} disabled={sources.length !== 1} />
        <Stars label="דירוג השורט" value={rating} onChange={setRating} />
        <label className="flex items-center gap-1"><input type="checkbox" checked={ai} onChange={(e) => setAi(e.target.checked)} />נסח תובנות אוטומטית עם AI</label>
        <Button variant="ghost" onClick={() => void pick()}>בחירת קובצי MP4</Button>
        <Button onClick={run} disabled={sources.length === 0 || libImport.running}>ייבא ושמור לספרייה</Button>
      </div>
      <input aria-label="הסבר קצר לדירוג (אופציונלי)" className="w-full rounded-md border border-ink-700 bg-ink-950 p-1.5 text-sm" placeholder="הסבר קצר: למה הדירוג הזה (אופציונלי)"
             value={reason} onChange={(e) => setReason(e.target.value)} disabled={sources.length !== 1} />
      {libImport.running && <p role="status" data-testid="lib-progress" className="text-sm text-slate-400">{libImport.text}</p>}
      {libImport.done && libImport.done.failed.length > 0 && (
        <ul role="alert" data-testid="lib-failed" className="space-y-1 text-sm text-red-300">
          {libImport.done.failed.map((f, i) => <li key={i}><Bidi mono>{String((f as { source?: string }).source ?? "")}</Bidi> — {String((f as { he_message?: string }).he_message ?? "")}</li>)}
        </ul>
      )}
      {libImport.done && libImport.done.imported.length > 0 && <p role="status" className="text-sm text-green-300">נשמרו בספרייה: <Bidi>{libImport.done.imported.length}</Bidi></p>}
      {rules.length > 0 && (
        <div data-testid="suggested-rules" className="space-y-2 rounded-md border border-ink-700 bg-ink-800 p-3 text-sm">
          <div className="font-medium">חוקי טעם מוצעים</div>
          <ul className="list-disc space-y-0.5 ps-5 text-slate-300">{rules.map((r) => <li key={r}>{r}</li>)}</ul>
          <Button onClick={addRules} disabled={added}>{added ? "נוסף לחוקי השורטס" : "הוסף לחוקי השורטס שלי"}</Button>
        </div>
      )}
      {(library?.items.length ?? 0) === 0 ? <p className="text-sm text-slate-500">הספרייה ריקה.</p> : (
        <div className="grid gap-3 sm:grid-cols-2" data-testid="lib-items">
          {library!.items.map((it) => <LibraryCard key={it.id} it={it} dir={library!.dir} onPlay={(path, label) => setPlay({ path, label })} />)}
        </div>
      )}
      {play && <OutputPlayer target={play} onClose={() => setPlay(null)} />}
    </Card>
  );
}
