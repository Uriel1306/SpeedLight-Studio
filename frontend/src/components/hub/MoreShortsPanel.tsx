import { useState } from "react";

import { actions, useApp } from "../../stores/app";
import type { ProjectSummary } from "../../types/protocol";
import { Badge, Bidi, Button, Modal, NumberBox, NumberRange, Progress } from "../common/ui";
import { ExamplePicker } from "../settings/ExamplePicker";

/** "הפק שורטס נוספים": more Shorts from a finished episode. The transcript and the master are reused, nothing is re-transcribed or re-rendered. */
export function MoreShortsPanel({ p, onClose }: { p: ProjectSummary; onClose: () => void }) {
  const { choices, keys, moreShorts, projects } = useApp();
  const live = projects.find((x) => x.dir === p.dir) ?? p;
  const [count, setCount] = useState(Math.min(5, Math.max(1, choices.shorts.max_count)));
  const [dur, setDur] = useState<[number, number]>([choices.shorts.min_duration_sec, choices.shorts.max_duration_sec]);
  const [guidance, setGuidance] = useState("");
  const [direct, setDirect] = useState(false);
  const [picked, setPicked] = useState<Set<string> | null>(null);
  const mine = moreShorts && moreShorts.dir === p.dir ? moreShorts : null;
  const running = mine?.running === true;
  const found = mine?.shorts ?? null;
  const chosen = picked ?? new Set((found ?? []).map((s) => String(s["id"])));
  const noKey = !keys[choices.provider];
  const close = () => { actions.closeMoreShorts(); onClose(); };

  return (
    <Modal title={`הפקת שורטס נוספים: ${p.display_name}`} onClose={close}>
      <div data-testid="more-shorts" className="space-y-4 text-sm">
        <p className="text-slate-400">העורכת תחפש בפרק שורטס חדשים, בלי להתחיל מחדש את התמלול ובלי לרנדר שוב את הפרק המלא. קטעים שכבר הפכו לשורטס לא ייבחרו שוב. שימו לב: הרצה מחדש של העריכה כולה (למשל אחרי שינוי פרסונה או מודל) תחליף גם את השורטס הנוספים.</p>
        {found === null && (
          <>
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-1">
                <div className="text-[12px] text-slate-300">כמה שורטס נוספים</div>
                <NumberBox label="כמה שורטס נוספים" value={count} min={1} max={20} onCommit={setCount} />
              </div>
              <NumberRange label="אורך שורט" unit=" שניות" min={15} max={180} step={5} low={dur[0]} high={dur[1]} onChange={(lo, hi) => hi - lo >= 10 && setDur([lo, hi])} />
            </div>
            <label className="block space-y-1">
              <span className="text-[12px] text-slate-300">הכוונה לעורכת (לא חובה)</span>
              <textarea aria-label="הכוונה לעורכת" dir="auto" rows={2} maxLength={600} value={guidance} onChange={(e) => setGuidance(e.target.value)}
                        placeholder="למשל: רגעים מצחיקים, או סיפורים אישיים של האורח"
                        className="w-full rounded-[3px] border border-ink-700 bg-ink-950 p-2 text-[13px]" />
            </label>
            <ExamplePicker projectDir={p.dir} selected={live.selected_short_example_ids} />
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={direct} onChange={(e) => setDirect(e.target.checked)} />
              הפקת הווידאו מיד, בלי לבדוק קודם את ההצעות
            </label>
            {noKey && <p role="alert" className="text-red-300">חסר מפתח API. הוסיפו אותו במסך ההגדרות.</p>}
            {running && (
              <div role="status" aria-live="polite" data-testid="more-shorts-progress" className="space-y-1.5">
                <p>{mine?.text || "עובד…"}</p>
                <Progress percent={mine?.percent ?? 0} />
                <Button variant="ghost" onClick={() => void actions.cancel()}>ביטול</Button>
              </div>
            )}
            <div className="flex gap-2">
              <Button disabled={running || noKey} onClick={() => void actions.generateMoreShorts({ dir: p.dir, count, minSec: dur[0], maxSec: dur[1], guidance, render: direct })}>
                התחל הפקת שורטס נוספים
              </Button>
              <Button variant="ghost" onClick={close}>סגירה</Button>
            </div>
          </>
        )}
        {found !== null && found.length === 0 && (
          <>
            <p role="status" className="text-yellow-300">לא נמצאו שורטס חדשים שלא חופפים למה שכבר הופק. אפשר לנסות הכוונה אחרת או לשנות את האורך.</p>
            <Button variant="ghost" onClick={() => actions.closeMoreShorts()}>חזרה</Button>
          </>
        )}
        {found !== null && found.length > 0 && (
          <>
            <p role="status" className={mine?.rendered ? "text-green-300" : "text-slate-300"}>
              {mine?.rendered ? `הופקו ${found.length} שורטס חדשים בתיקיית Shorts של הפרויקט.` : `נמצאו ${found.length} שורטס חדשים. בחרו אילו להפיק:`}
            </p>
            <ul className="space-y-1.5">
              {found.map((s) => {
                const id = String(s["id"]);
                const r = (s["rationale"] ?? {}) as Record<string, unknown>;
                return (
                  <li key={id} className="flex items-start gap-2 rounded-[4px] border border-ink-700 bg-ink-950 p-2">
                    {!mine?.rendered && <input type="checkbox" aria-label={`הפק ${id}`} checked={chosen.has(id)}
                           onChange={() => { const n = new Set(chosen); if (n.has(id)) n.delete(id); else n.add(id); setPicked(n); }} />}
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2"><Bidi mono>{id}</Bidi><span className="font-medium">{String(s["title_he"] ?? "")}</span><Badge>ציון {String(s["virality"] ?? 0)}</Badge></div>
                      <div className="text-[12px] text-slate-400">{String(r["why_he"] ?? "")}</div>
                    </div>
                  </li>
                );
              })}
            </ul>
            <div className="flex gap-2">
              {!mine?.rendered && (
                <Button disabled={running || chosen.size === 0} onClick={() => void actions.renderMoreShorts(p.dir, [...chosen])}>הפקת הווידאו של הנבחרים</Button>
              )}
              <Button variant="ghost" onClick={close}>{mine?.rendered ? "סגירה" : "ביטול"}</Button>
            </div>
            {running && <div role="status" aria-live="polite"><p>{mine?.text}</p><Progress percent={mine?.percent ?? 0} /></div>}
          </>
        )}
      </div>
    </Modal>
  );
}
