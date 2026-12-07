import { useEffect, useState, type ReactNode } from "react";

import * as engine from "../../engine";
import { Skeleton } from "./ui";

/** Absolute path of a project-relative file, with forward slashes (the asset protocol / dev-server `/media` accept both). */
export const inProject = (dir: string, rel: string) => `${dir}/${rel}`.replace(/\\/g, "/");

/** A video still. `path` null = an older project without a thumbnail: a dark placeholder with a play glyph, never a broken image.
 *  While the URL resolves / the image decodes: a shimmer of the same 16:9 box (no layout shift). */
export function Thumb({ path, alt, className = "", children }: { path: string | null | undefined; alt: string; className?: string; children?: ReactNode }) {
  const [src, setSrc] = useState<string | null>(null);
  const [state, setState] = useState<"loading" | "ok" | "none">(path ? "loading" : "none");
  useEffect(() => {
    let alive = true;
    setSrc(null);
    setState(path ? "loading" : "none");
    if (path) void engine.fileUrl(path).then((u) => alive && setSrc(u)).catch(() => alive && setState("none"));
    return () => { alive = false; };
  }, [path]);
  return (
    <div data-testid="thumb" data-state={state} className={`relative aspect-video overflow-hidden bg-ink-950 ${className}`}>
      {state === "loading" && <Skeleton className="absolute inset-0 !rounded-none" />}
      {state === "none" && (
        <div aria-hidden="true" className="absolute inset-0 flex items-center justify-center bg-[radial-gradient(circle_at_50%_40%,#171C26,#090B0E_70%)]">
          <svg width="34" height="34" viewBox="0 0 34 34"><circle cx="17" cy="17" r="16" fill="none" stroke="#262D3A" strokeWidth="1.5" /><path d="M14 11 L23 17 L14 23 Z" fill="#33405A" /></svg>
        </div>
      )}
      {src && state !== "none" && (
        <img src={src} alt={alt} loading="lazy" draggable={false} onLoad={() => setState("ok")} onError={() => setState("none")}
             className={`absolute inset-0 h-full w-full object-cover transition-opacity duration-300 ${state === "ok" ? "opacity-100" : "opacity-0"}`} />
      )}
      {children}
    </div>
  );
}
