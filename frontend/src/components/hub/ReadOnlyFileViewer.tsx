import { useState } from "react";

import { useApp, actions } from "../../stores/app";
import { Bidi, Button, Modal } from "../common/ui";

/** Read-only text viewer: the engine reads the file (path policy enforced there), nothing here can write. */
export function ReadOnlyFileViewer() {
  const viewer = useApp((s) => s.viewer);
  const [copied, setCopied] = useState(false);
  if (!viewer) return null;
  const name = viewer.path.split(/[\\/]/).pop() ?? viewer.path;
  const isMd = name.endsWith(".md");
  const sheet = name === "Edit_Sheet_HE.txt";
  const copy = async () => { try { await navigator.clipboard.writeText(viewer.content); setCopied(true); setTimeout(() => setCopied(false), 2000); } catch { setCopied(false); } };
  return (
    <Modal title={sheet ? "דוח עריכה (להיכנס/לצאת)" : name} onClose={actions.closeViewer}>
      <div className="mb-3 flex items-center justify-between text-xs text-slate-400">
        <Bidi mono>{viewer.path}</Bidi>
        <div className="flex gap-2">
          {sheet && <Button onClick={() => void copy()}>{copied ? "הועתק ✓" : "העתק לוואטסאפ / דוקס"}</Button>}
          <Button variant="ghost" onClick={() => void actions.reveal(viewer.path)}>הצג בסייר</Button>
        </div>
      </div>
      <pre data-testid="viewer-text" dir={isMd || /[\u0590-\u05ff]/.test(viewer.content.slice(0, 400)) ? "rtl" : "ltr"}
           className="whitespace-pre-wrap break-words rounded bg-ink-950 p-4 text-sm leading-relaxed">
        {viewer.content}
      </pre>
    </Modal>
  );
}
