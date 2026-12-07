import { useEffect, useState } from "react";

import { Bidi, Button, Loading, Skeleton } from "../common/ui";
import { actions, useApp } from "../../stores/app";

/** Per project: which Shorts-library examples the AI may learn from. Everything is checked unless the editor says otherwise.
 *  With `projectDir` the choice is saved to project.json at once; without one (a project that does not exist yet) `onSelect` gets it. */
export function ExamplePicker({ projectDir, selected, onSelect, defaultOpen = false }: {
  projectDir?: string; selected: string[] | null | undefined; onSelect?: (ids: string[] | null) => void; defaultOpen?: boolean;
}) {
  const { library } = useApp();
  const [open, setOpen] = useState(defaultOpen);
  useEffect(() => { if (open && !library) void actions.send({ type: "list_short_examples" } as never); }, [open, library]);
  const items = library?.items ?? [];
  const [local, setLocal] = useState<string[] | null | undefined>(undefined);   // optimistic, so two quick clicks both count
  useEffect(() => setLocal(undefined), [selected]);
  const cur = local === undefined ? selected : local;
  const active = new Set(cur ?? items.map((i) => i.id));
  const send = (ids: string[] | null) => {
    setLocal(ids);
    if (onSelect) onSelect(ids);
    else if (projectDir) void actions.send({ type: "update_project_meta", project_dir: projectDir, selected_short_example_ids: ids } as never);
  };
  const toggle = (id: string) => {
    const next = new Set(active);
    if (next.has(id)) next.delete(id); else next.add(id);
    send(items.every((i) => next.has(i.id)) ? null : [...next]);
  };
  return (
    <div className="border-t border-white/[0.05] pt-3" data-testid="example-picker">
      <button className="text-sm text-brand-400 hover:underline" aria-expanded={open} onClick={() => setOpen(!open)}>
        דוגמאות שורטס פעילות לפרק זה {open ? "▴" : "▾"}
      </button>
      {open && (
        <div className="mt-2 space-y-2">
          {!library ? <Loading label="טוען את ספריית השורטס"><Skeleton lines={3} /></Loading> : items.length === 0 ? <p className="text-sm text-slate-500">הספרייה ריקה. אפשר להוסיף שורטס בהגדרות.</p> : (
            <>
              <div className="flex gap-2">
                <Button variant="ghost" onClick={() => send(null)}>בחר הכל</Button>
                <Button variant="ghost" onClick={() => send([])}>נקה</Button>
              </div>
              <p className="text-xs text-slate-500">שורטס שיתווספו לספרייה אחרי הבחירה לא ייכללו כאן אוטומטית. דוגמאות בדירוג 3 כוכבים אינן משפיעות.</p>
              <ul className="max-h-48 space-y-1 overflow-auto text-sm">
                {items.map((it) => (
                  <li key={it.id}>
                    <label className="flex items-center gap-2">
                      <input type="checkbox" aria-label={`דוגמה ${it.id}`} checked={active.has(it.id)} onChange={() => toggle(it.id)} />
                      <span>{it.display_name}</span><Bidi mono>{it.id}</Bidi>
                      <span className="text-yellow-300" aria-label={`דירוג ${it.rating} מתוך 5`}>{"★".repeat(it.rating)}</span>
                    </label>
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      )}
    </div>
  );
}
