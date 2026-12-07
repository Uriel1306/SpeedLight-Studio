import { useState, type ReactNode } from "react";

import { codeText } from "../../i18n/he";
import { Bidi, Button } from "./ui";

/** A failure the editor can act on: the Hebrew reason up front, the raw technical text right there (never hidden), copy + retry. */
export function ErrorBanner({ message, code, technical, onRetry, retryLabel = "נסה שוב", children, testId = "error-card" }: {
  message: string; code?: string | null; technical?: string | null; onRetry?: () => void; retryLabel?: string; children?: ReactNode; testId?: string;
}) {
  const [copied, setCopied] = useState(false);
  const text = [code, message, technical].filter(Boolean).join("\n");
  const copy = () => {
    void navigator.clipboard?.writeText(text).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1800); }).catch(() => undefined);
  };
  return (
    <section role="alert" data-testid={testId} className="rounded-lg bg-red-500/[0.12] p-4 shadow-hair ring-1 ring-inset ring-red-400/40">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <p className="text-[15px] font-semibold text-red-200">{message || (code ? codeText(code) : "הפעולה נכשלה")}</p>
          {code && <p className="text-[11px] text-red-300/80"><Bidi mono>{code}</Bidi></p>}
        </div>
        <div className="flex flex-wrap gap-2">
          {onRetry && <Button onClick={onRetry}>{retryLabel}</Button>}
          {children}
          <Button variant="ghost" onClick={copy}>{copied ? "הועתק ✓" : "העתק שגיאה"}</Button>
        </div>
      </div>
      {technical && (
        <details open className="mt-3">
          <summary className="cursor-pointer text-[12px] text-red-200/90">פרטים טכניים / לוג שגיאה</summary>
          <pre data-testid="technical-detail" dir="ltr" className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap break-words rounded-md bg-black/40 p-3 font-mono text-[12px] leading-5 text-red-100">{technical}</pre>
        </details>
      )}
    </section>
  );
}
