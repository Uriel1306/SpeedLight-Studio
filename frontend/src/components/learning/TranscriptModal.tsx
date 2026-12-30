import { useCallback, useEffect } from "react";

import { learning, useApp } from "../../stores/app";
import { Bidi, Loading, Modal, Skeleton } from "../common/ui";

const KIND = { manual: "כתוביות שהועלו לסרטון", auto: "כתוביות אוטומטיות", embedded: "כתוביות מהפלטפורמה", fallback: "תמלול מקומי" } as const;
const IN_LANG = { he: "בעברית", en: "באנגלית" } as const;

/** The subtitles of one library video, fetched only when it is opened. The engine answers in the current subtitle language. */
export function TranscriptModal() {
  const open = useApp((s) => s.transcript);
  const close = useCallback(() => learning.closeTranscript(), []);
  useEffect(() => close, [close]);                       // leaving the screen closes it
  if (!open) return null;
  const d = open.data;
  const lang = d ? IN_LANG[d.target_lang] : "";
  const empty = !d ? "" : d.status === "missing" ? `אין לסרטון כתוביות ${lang}.`
    : d.status === "lang_mismatch" ? `הכתוביות של הסרטון אינן ${lang}.`
    : d.status === "error" ? "לא הצלחנו לקרוא את הכתוביות של הסרטון. ננסה שוב בסנכרון הבא."
    : `עוד לא נאספו לסרטון כתוביות ${lang}. הן ייאספו בסנכרון הבא.`;
  return (
    <Modal title={`כתוביות: ${open.title}`} onClose={close}>
      {open.error ? <p role="alert" data-testid="transcript-error" className="text-[13px] text-red-300">{open.error}</p>
        : !d ? <Loading label="טוען כתוביות"><Skeleton lines={6} /></Loading>
        : d.status !== "ok" ? <p data-testid="transcript-empty" className="py-6 text-center text-[13px] text-slate-400">{empty}</p>
        : (
          <>
            <p className="mb-3 text-xs text-slate-400">
              {d.source_kind ? KIND[d.source_kind] : ""} · <Bidi mono>{(d.char_count ?? 0).toLocaleString("en-US")}</Bidi> תווים{d.style_only ? " · לא משמש לתזמון חיתוכים" : ""}
            </p>
            <div data-testid="transcript-text" dir={d.target_lang === "he" ? "rtl" : "ltr"} lang={d.target_lang} tabIndex={0}
                 className="whitespace-pre-wrap break-words rounded bg-ink-950 p-4 text-sm leading-relaxed">{d.text}</div>
          </>
        )}
    </Modal>
  );
}
