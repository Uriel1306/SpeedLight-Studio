import { useApp, actions } from "../../stores/app";
import { Bidi, Button, Modal } from "../common/ui";

/** Read-only text viewer: the engine reads the file (path policy enforced there), nothing here can write. */
export function ReadOnlyFileViewer() {
  const viewer = useApp((s) => s.viewer);
  if (!viewer) return null;
  const name = viewer.path.split(/[\\/]/).pop() ?? viewer.path;
  const isMd = name.endsWith(".md");
  return (
    <Modal title={name} onClose={actions.closeViewer}>
      <div className="mb-3 flex items-center justify-between text-xs text-slate-400">
        <Bidi mono>{viewer.path}</Bidi>
        <Button variant="ghost" onClick={() => void actions.reveal(viewer.path)}>הצג בסייר</Button>
      </div>
      <pre data-testid="viewer-text" dir={isMd || /[\u0590-\u05ff]/.test(viewer.content.slice(0, 400)) ? "rtl" : "ltr"}
           className="whitespace-pre-wrap break-words rounded bg-ink-950 p-4 text-sm leading-relaxed">
        {viewer.content}
      </pre>
    </Modal>
  );
}
