import { useEffect, useRef, useState } from "react";

import { ErrorBanner } from "../common/ErrorBanner";
import { Badge, Bidi, Button, ConfirmDialog, Loading, Panel, Skeleton, StarRating } from "../common/ui";
import { OutputPlayer } from "../hub/OutputPlayer";
import { actions, useApp } from "../../stores/app";

type Item = Record<string, any>;   // eslint-disable-line @typescript-eslint/no-explicit-any
const stars = (n: number) => "★".repeat(n) + "☆".repeat(5 - n);
const clock = (sec: number) => `${Math.floor(sec / 60)}:${String(Math.floor(sec % 60)).padStart(2, "0")}`;
/** Same rule as the engine: names are unique ignoring case and spacing. */
const nameKey = (s: string) => s.split(/\s+/).filter(Boolean).join(" ").toLowerCase();
const stem = (path: string) => (path.split(/[\\/]/).pop() ?? path).replace(/\.[^.]+$/, "").slice(0, 80);
const field = "w-full rounded-md border border-ink-700 bg-ink-950 px-2 py-1 text-[12px]";

interface Row { key: number; source: string; name: string; rating: number; reason: string }

function LibraryCard({ it, dir, onPlay }: { it: Item; dir: string; onPlay: (path: string, label: string) => void }) {
  const [confirmDel, setConfirmDel] = useState(false);
  const [name, setName] = useState<string>(it.display_name);
  const [reason, setReason] = useState<string>(it.reason ?? "");
  useEffect(() => { setName(it.display_name); setReason(it.reason ?? ""); }, [it]);
  const update = (fields: Record<string, unknown>) => void actions.send({ type: "update_short_example", short_id: it.id, fields } as never);
  return (
    <article data-testid={`lib-${it.id}`} className="space-y-2 rounded-lg border border-ink-700 bg-ink-800 p-2.5">
      <div className="flex items-center gap-2">
        <input aria-label={`שם ${it.id}`} className={field} value={name} maxLength={80} onChange={(e) => setName(e.target.value)}
               onBlur={() => name.trim() && name !== it.display_name && update({ display_name: name })} />
        <Badge tone={it.rating >= 4 ? "ok" : it.rating <= 2 ? "warn" : "neutral"}><span aria-label={`דירוג ${it.rating} מתוך 5`}>{stars(it.rating)}</span></Badge>
      </div>
      <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-400">
        <Bidi mono>{it.id}</Bidi><Bidi mono>{clock(it.duration_sec ?? 0)}</Bidi>
        {it.platform && it.platform !== "local" && <Bidi>{it.platform}</Bidi>}
      </div>
      {it.hook && <p className="text-[12px] text-slate-300">פתיח: ״{it.hook}״</p>}
      <StarRating label={`דירוג ${it.id}`} value={it.rating} onChange={(n) => n !== it.rating && update({ rating: n })} />
      <label className="block text-[11px] text-slate-400">הסבר קצר: למה הדירוג הזה
        <textarea aria-label={`סיבה ${it.id}`} rows={2} className={`${field} mt-1`} value={reason} onChange={(e) => setReason(e.target.value)}
                  onBlur={() => reason !== (it.reason ?? "") && update({ reason })} />
      </label>
      <div className="flex flex-wrap gap-2">
        <Button variant="ghost" aria-label={`נגן ${it.id}`} onClick={() => onPlay(`${dir}/${it.id}/video.mp4`.replace(/\\/g, "/"), name)}>▶ תצוגה מקדימה</Button>
        <Button variant="danger" aria-label={`מחיקה ${it.id}`} onClick={() => setConfirmDel(true)}>מחיקה</Button>
        {confirmDel && (
          <ConfirmDialog testId="delete-short-confirm" title={`מחיקת שורט ${it.id}`} confirmLabel="כן, מחק" onCancel={() => setConfirmDel(false)}
            onConfirm={() => { setConfirmDel(false); void actions.send({ type: "delete_short_example", short_id: it.id } as never); }}
            erase={<p>השורט ״{it.display_name}״ (קובץ הווידאו, התמלול והתובנות שלו) יימחק מהספרייה.</p>}
            keep={<p>שאר השורטס בספרייה, מדריכי הסגנון, מפתחות ה-API, התקרות ויומן ההוצאות.</p>} />
        )}
      </div>
    </article>
  );
}

/** One global library, used by every project: the editor teaches the AI her taste once. */
export function ShortsLibrary() {
  const { library, libImport, persona } = useApp();
  const [rows, setRows] = useState<Row[]>([]);
  const [draft, setDraft] = useState("");
  const [oneRating, setOneRating] = useState(5);
  const [oneReason, setOneReason] = useState("");
  const [ai, setAi] = useState(false);
  const [play, setPlay] = useState<{ path: string; label: string } | null>(null);
  const [added, setAdded] = useState(false);
  const seq = useRef(0);
  useEffect(() => { void actions.send({ type: "list_short_examples" } as never); }, []);

  /** Every pasted line / picked file becomes ITS OWN row: its own name, stars and explanation. */
  const addSources = (sources: string[], names?: string[]) => {
    const clean = sources.map((s) => s.trim()).filter(Boolean);
    if (!clean.length) return;
    const base = seq.current;
    seq.current += clean.length;                       // keys are reserved outside the state updater (it may run twice in StrictMode)
    setRows((cur) => {
      const have = new Set(cur.map((r) => r.source));
      const fresh = clean.map((source, i) => ({ source, name: names?.[i] ?? "" })).filter((x) => !have.has(x.source) && have.add(x.source));   // also drops repeats inside one paste
      return [...cur, ...fresh.map((x, i) => ({ key: base + i + 1, source: x.source, name: x.name, rating: 5, reason: "" }))];
    });
  };
  const pasteOrEnter = () => { addSources(draft.split(/\s*[\n\r]+\s*/)); setDraft(""); };
  const pick = async () => {
    const picked = await actions.pickNative<string[]>("pick_videos");
    if (picked?.length === 1) setDraft(picked[0]!);         // one file = the add form below; several = one staged row each
    else if (picked?.length) addSources(picked, picked.map(stem));
  };
  /** One Short, saved immediately with its own stars and explanation (the staged list below stays for batches). */
  const addOne = () => {
    const source = draft.trim();
    if (!source || /[\n\r]/.test(source)) return;
    void actions.send({ type: "import_short_examples", analyze_with_ai: ai,
      items: [{ source, rating: oneRating, ...(oneReason.trim() ? { reason: oneReason.trim() } : {}) }] } as never);
    setDraft(""); setOneReason(""); setOneRating(5);
  };
  const patchRow = (key: number, p: Partial<Row>) => setRows((cur) => cur.map((r) => (r.key === key ? { ...r, ...p } : r)));

  const taken = new Set((library?.items ?? []).map((i: Item) => nameKey(String(i.display_name))));
  const dupes = new Set<number>();
  const seen = new Map<string, number>();
  for (const r of rows) {
    const k = nameKey(r.name);
    if (!k) continue;
    if (taken.has(k) || seen.has(k)) { dupes.add(r.key); if (seen.has(k)) dupes.add(seen.get(k)!); }
    seen.set(k, r.key);
  }
  const run = () => {
    void actions.send({ type: "import_short_examples", analyze_with_ai: ai,
      items: rows.map((r) => ({ source: r.source, rating: r.rating, ...(r.name.trim() ? { display_name: r.name.trim() } : {}), ...(r.reason.trim() ? { reason: r.reason.trim() } : {}) })) } as never);
    setRows([]); setAdded(false);
  };
  const rules = libImport.done?.suggested_rules ?? [];
  const addRules = () => {
    const cur = ((persona as { parsed?: { shorts?: { hook_rules?: string[] } } } | null)?.parsed?.shorts?.hook_rules) ?? [];
    void actions.send({ type: "patch_persona", scope: "app", fields: { "shorts.hook_rules": [...new Set([...cur, ...rules])] } } as never);
    setAdded(true);
  };
  return (
    <Panel title="ספריית שורטס (משותפת לכל הפרויקטים)" data-testid="shorts-library">
      <p className="text-[12px] text-slate-400">שורטס שאהבתם או שפחות עבדו. לכל שורט דירוג והסבר משלו, והעורכת לומדת מהם בכל הפרויקטים.</p>

      <section data-testid="importer" className="space-y-2">
        <h3 className="text-[13px] font-semibold text-slate-100">הוספת שורטס לספרייה</h3>
        <div className="flex flex-wrap items-center gap-2">
          <input aria-label="הדבקת קישור או נתיב קובץ" dir="ltr" spellCheck={false} value={draft} onChange={(e) => setDraft(e.target.value)}
                 onPaste={(e) => {
                   const t = e.clipboardData.getData("text");
                   if (/[\n\r]/.test(t.trim())) { e.preventDefault(); addSources(t.split(/\s*[\n\r]+\s*/)); }      // a multi-line paste = one row per line
                 }}
                 onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); pasteOrEnter(); } }}
                 placeholder="הדביקו קישור או נתיב (שורה לכל שורט)" className={`${field} min-w-64 flex-1 font-mono`} />
          <Button variant="ghost" onClick={() => void pick()}>בחר קובץ MP4</Button>
        </div>
        <div data-testid="add-one" className="flex flex-wrap items-center gap-3">
          <StarRating label="דירוג השורט להוספה" value={oneRating} onChange={setOneRating} />
          <input aria-label="למה השורט הזה עבד / לא עבד?" value={oneReason} maxLength={300} placeholder="למה השורט הזה עבד / לא עבד?"
                 onChange={(e) => setOneReason(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addOne(); } }} className={`${field} min-w-64 flex-1`} />
          <Button onClick={addOne} disabled={!draft.trim() || libImport.running}>הוסף לספרייה</Button>
          <Button variant="ghost" onClick={pasteOrEnter} disabled={!draft.trim()}>הוספה לרשימה (ייבוא מרוכז)</Button>
        </div>

        {rows.length === 0 ? <p className="text-[12px] text-slate-500">עוד לא נוספו שורטס. הדביקו קישורים (שורה לכל קישור) או בחרו קבצים.</p> : (
          <ul data-testid="staged-rows" className="divide-y divide-ink-700 rounded-lg border border-ink-700">
            {rows.map((r, i) => {
              const n = i + 1, bad = dupes.has(r.key);
              return (
                <li key={r.key} data-testid="staged-row" className="grid items-start gap-2 bg-ink-800 p-2 md:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)_auto_minmax(0,1.6fr)_auto]">
                  <div className="min-w-0 pt-1 text-[12px] text-slate-400"><Bidi mono><span title={r.source} className="block truncate">{r.source}</span></Bidi></div>
                  <label className="block"><input aria-label={`שם ייחודי ${n}`} aria-invalid={bad} value={r.name} maxLength={80} placeholder="שם יוגדר אוטומטית"
                                                  onChange={(e) => patchRow(r.key, { name: e.target.value })} className={`${field} ${bad ? "border-red-600" : ""}`} />
                    {bad && <span role="alert" className="mt-0.5 block text-[11px] text-red-300">{E_DUP}</span>}
                  </label>
                  <StarRating label={`דירוג שורט ${n}`} value={r.rating} onChange={(v) => patchRow(r.key, { rating: v })} />
                  <input aria-label={`הסבר קצר לעורכת ${n}`} value={r.reason} placeholder="למה השורט הזה עבד או נכשל" maxLength={300}
                         onChange={(e) => patchRow(r.key, { reason: e.target.value })} className={field} />
                  <Button variant="ghost" aria-label={`הסרת שורה ${n}`} onClick={() => setRows((cur) => cur.filter((x) => x.key !== r.key))}>✕</Button>
                </li>
              );
            })}
          </ul>
        )}

        <div data-testid="import-bar" className="flex flex-wrap items-center justify-between gap-3 border-t border-ink-700 pt-2">
          <label className="flex items-center gap-1.5 text-[12px]"><input type="checkbox" checked={ai} onChange={(e) => setAi(e.target.checked)} />נסח תובנות אוטומטית עם AI</label>
          <Button onClick={run} disabled={rows.length === 0 || libImport.running || dupes.size > 0}>ייבא ושמור את כל השורטס לספרייה ({rows.length})</Button>
        </div>
      </section>

      {libImport.running && <p role="status" data-testid="lib-progress" className="text-[12px] text-slate-400">{libImport.text}</p>}
      {libImport.done && libImport.done.failed.length > 0 && (
        <ErrorBanner testId="lib-failed" message={libImport.done.failed.map((f) => String((f as { he_message?: string }).he_message ?? "")).filter(Boolean).join(" · ") || "הייבוא נכשל"}
                     code={String((libImport.done.failed[0] as { code?: string }).code ?? "")}
                     technical={libImport.done.failed.map((f) => `${String((f as { source?: string }).source ?? "")}: ${String((f as { technical_detail?: string }).technical_detail ?? (f as { code?: string }).code ?? "")}`).join("\n")}
                     onRetry={() => { void actions.send({ type: "list_short_examples" } as never); }} retryLabel="רענון הספרייה ונסיון חוזר" />
      )}
      {libImport.done && libImport.done.imported.length > 0 && <p role="status" className="text-[12px] text-green-300">נשמרו בספרייה: <Bidi>{libImport.done.imported.length}</Bidi></p>}
      {rules.length > 0 && (
        <div data-testid="suggested-rules" className="space-y-2 rounded-lg border border-ink-700 bg-ink-800 p-3 text-[12px]">
          <div className="font-medium">חוקי טעם מוצעים</div>
          <ul className="list-disc space-y-0.5 ps-5 text-slate-300">{rules.map((r) => <li key={r}>{r}</li>)}</ul>
          <Button onClick={addRules} disabled={added}>{added ? "נוסף לחוקי השורטס" : "הוסף לחוקי השורטס שלי"}</Button>
        </div>
      )}
      {!library ? (
        <Loading label="טוען את ספריית השורטס">
          <div data-testid="lib-skeleton" className="grid gap-3 sm:grid-cols-2">{[0, 1].map((i) => <div key={i} className="surface-2 space-y-2 p-3"><Skeleton className="h-6 w-2/3" /><Skeleton lines={2} /></div>)}</div>
        </Loading>
      ) : library.items.length === 0 ? <p className="text-[12px] text-slate-500">הספרייה ריקה.</p> : (
        <div className="grid gap-3 sm:grid-cols-2" data-testid="lib-items">
          {library!.items.map((it) => <LibraryCard key={it.id} it={it} dir={library!.dir} onPlay={(path, label) => setPlay({ path, label })} />)}
        </div>
      )}
      {play && <OutputPlayer target={play} onClose={() => setPlay(null)} />}
    </Panel>
  );
}

const E_DUP = "כבר יש שורט בשם הזה. בחרו שם אחר";
