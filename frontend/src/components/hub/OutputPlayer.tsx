import { useEffect, useState } from "react";

import * as engine from "../../engine";
import { parseSrt, type Cue } from "../../lib/player";
import { Button, Card } from "../common/ui";
import { VideoPlayer } from "../player/VideoPlayer";

export interface PlayTarget { path: string; label: string; srtPath?: string }

/** Plays a finished output (the clean master or a Short) straight from disk through the asset protocol / dev-server Range endpoint. */
export function OutputPlayer({ target, onClose }: { target: PlayTarget; onClose: () => void }) {
  const [src, setSrc] = useState<string | null>(null);
  const [cues, setCues] = useState<Cue[]>([]);
  useEffect(() => {
    let alive = true;
    setSrc(null);
    setCues([]);
    void engine.fileUrl(target.path).then((u) => alive && setSrc(u)).catch(() => undefined);
    if (target.srtPath) {
      void engine.fileUrl(target.srtPath).then((u) => fetch(u)).then((r) => (r.ok ? r.text() : "")).then((t) => alive && setCues(parseSrt(t))).catch(() => undefined);
    }
    return () => { alive = false; };
  }, [target]);
  return (
    <Card className="space-y-2" data-testid="output-player">
      <div className="flex items-center justify-between"><h2 className="font-semibold">{target.label}</h2><Button variant="ghost" onClick={onClose}>סגירה</Button></div>
      <VideoPlayer src={src} cues={cues} label={target.label} />
    </Card>
  );
}
