"""Generate a tiny mp4 + same-name SRT (UTF-8 BOM, RLM per line) to verify Hebrew/RTL rendering in a real player.

    python scripts/make_player_check.py [out_dir]      -> out_dir/player_check.mp4 + player_check.srt

Open the mp4 in VLC and in the Windows media player (the .srt next to it loads automatically) and tick docs/PLAYER_CHECK.md.
"""
from __future__ import annotations

import subprocess
import sys
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from podcast_engine.export import captions_writer as cw  # noqa: E402

CUES = [
    (Fraction(0), Fraction(2), ["שלום עולם, זה פרק 81!", "שורה שנייה: 100% בדיקה (עם סוגריים)."]),
    (Fraction(2), Fraction(4), ["Episode 81 – עם מילים באנגלית באמצע"]),
    (Fraction(4), Fraction(6), ["״כעעןןןן״ — מירכאות וגרשיים: ג'ינס"]),
]


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "player_check")
    out.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=25:duration=6",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=6", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", str(out / "player_check.mp4")], check=True)
    (out / "player_check.srt").write_bytes(cw.write_srt(CUES, True, True))
    print(f"wrote {out / 'player_check.mp4'} and {out / 'player_check.srt'}")


if __name__ == "__main__":
    main()
