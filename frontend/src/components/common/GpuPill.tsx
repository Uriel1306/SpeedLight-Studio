import { useId, useState } from "react";

import { useApp } from "../../stores/app";
import { Bidi } from "./ui";

/** Top-bar hardware pill: `⚡ GPU פעיל` when a GPU encoder really works, otherwise `CPU בלבד`. Hover / focus opens the details card. */
export function GpuPill() {
  const { gpu, gpuPending } = useApp();
  const [open, setOpen] = useState(false);
  const id = useId();
  if (!gpu) return gpuPending ? <span data-testid="gpu-pending" role="status" className="inline-flex h-6 items-center rounded-full bg-white/[0.04] px-2.5 text-[12px] text-slate-500 ring-1 ring-inset ring-white/10">בודק <Bidi>GPU</Bidi>...</span> : null;
  const on = gpu.hw_accel;
  const tone = on ? "bg-emerald-500/10 text-emerald-300 ring-emerald-400/25" : "bg-white/[0.04] text-slate-400 ring-white/10";
  const row = "flex items-baseline justify-between gap-4";
  return (
    <div className="relative" onMouseEnter={() => setOpen(true)} onMouseLeave={() => setOpen(false)}>
      <button type="button" data-testid="gpu-pill" aria-describedby={open ? id : undefined} aria-expanded={open}
              onFocus={() => setOpen(true)} onBlur={() => setOpen(false)} onKeyDown={(e) => e.key === "Escape" && setOpen(false)}
              className={`inline-flex h-6 items-center gap-1 rounded-full px-2.5 text-[12px] font-medium ring-1 ring-inset ${tone}`}>
        {on ? <>⚡ <Bidi>GPU</Bidi> פעיל</> : <><Bidi>CPU</Bidi> בלבד</>}
      </button>
      {open && (
        <div id={id} role="tooltip" data-testid="gpu-popover" className="absolute end-0 top-full z-30 mt-2 w-72 space-y-1.5 rounded-lg bg-ink-900 p-3 text-[12px] text-slate-300 shadow-elev-3 ring-1 ring-white/10">
          <div className={row}><span className="text-slate-500">כרטיס גרפי</span><Bidi>{gpu.gpu_name || "לא זוהה"}</Bidi></div>
          <div className={row}><span className="text-slate-500">זיכרון</span><Bidi>{gpu.memory_label || "—"}</Bidi></div>
          <div className={row}><span className="text-slate-500">מקודד וידאו פעיל</span><span><Bidi mono>{gpu.video_encoder}</Bidi> · איכות גבוהה</span></div>
          <div className={row}><span className="text-slate-500">מנוע תמלול</span><Bidi>{gpu.asr_label}</Bidi></div>
          <p className="border-t border-white/[0.06] pt-1.5 text-slate-400">{on ? "האצת חומרה פעילה לקידוד הפרק והשורטס" : "הקידוד רץ על המעבד באיכות גבוהה"}</p>
        </div>
      )}
    </div>
  );
}
