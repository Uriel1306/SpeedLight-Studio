import { useState } from "react";

import { Button, Card } from "../common/ui";

/** The Hebrew rough-cut sheet (`Edit_Sheet_HE.txt`): one click copies it for WhatsApp / Docs, the preview shows exactly what is copied. */
export function EditSheet({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try { await navigator.clipboard.writeText(text); setCopied(true); setTimeout(() => setCopied(false), 2000); } catch { setCopied(false); }
  };
  return (
    <Card className="space-y-2" data-testid="edit-sheet">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-[15px] font-semibold">דוח עריכה מהראף</h2>
        <Button variant="ghost" disabled={!text} onClick={() => void copy()}>{copied ? "הועתק ✓" : "העתק דוח עריכה (עריכה מהראף)"}</Button>
      </div>
      <details>
        <summary className="cursor-pointer text-[13px] text-slate-400">תצוגה מקדימה של הדוח</summary>
        <pre data-testid="edit-sheet-text" dir="rtl" className="mt-2 max-h-72 overflow-auto whitespace-pre-wrap rounded-md bg-ink-950 p-3 text-[13px] leading-relaxed text-slate-200 shadow-hair">{text}</pre>
      </details>
    </Card>
  );
}
