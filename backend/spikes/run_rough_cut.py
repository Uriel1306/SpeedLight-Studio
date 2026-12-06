"""M0 spike (c): run the rough-cut parser + Quote Snapper on a report against a real ASR word list.

  python spikes/run_rough_cut.py --report <txt|docx> --words <bench .words.json>
        [--assets-aliases '{"intro":["פתיח"],"meunyan_beat":["ביט מעוניין"]}']
        [--expect <expect.json>]   # optional {anchor_key: [t_lo, t_hi]} acceptance windows
Prints the review table (what the Review screen will show) and, with --expect, an accuracy summary.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from podcast_engine.pipeline.rough_cut.executor import execute  # noqa: E402
from podcast_engine.pipeline.rough_cut.lexer import load_report, structure  # noqa: E402
from podcast_engine.pipeline.rough_cut.snapper import Word  # noqa: E402

DOT = {"green": "🟢", "yellow": "🟡", "red": "🔴"}


def fmt(t: float | None) -> str:
    if t is None:
        return "  —   "
    m, s = divmod(t, 60)
    return f"{int(m):02d}:{s:05.2f}"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", type=Path, required=True)
    ap.add_argument("--words", type=Path, required=True)
    ap.add_argument("--assets-aliases", default='{"intro":["פתיח","אינטרו"],"meunyan_beat":["ביט מעוניין","הביט של מעוניין"]}')
    ap.add_argument("--expect", type=Path)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()

    raw = json.loads(args.words.read_text(encoding="utf-8"))
    words = [Word(i, w["text"], w["start"], w["end"]) for i, w in enumerate(raw)]
    text = load_report(args.report)
    cmds = structure(text, json.loads(args.assets_aliases))
    res = execute(cmds, words)

    print(f"semantics={res.semantics}  drift={res.drift}  commands={len(cmds)}  words={len(words)}\n")
    print("קוד עוגן                 ביטחון  ציון  מרווח   Δt     זמן      מילה בתמלול  |  ציטוט מהדוח")
    for s in res.snaps:
        w = words[s.word_idx].text if s.word_idx is not None else "—"
        dt = "  —  " if s.delta_t is None else f"{s.delta_t:+5.1f}"
        print(f"{s.anchor.key:24} {DOT[s.confidence]}    {s.score:5.1f} {s.margin:6.1f} {dt}  {fmt(s.time)}  {w:12} |  {s.anchor.quote}"
              + (f"   [{'; '.join(s.notes)}]" if s.notes else ""))

    print("\nKeepIntervals:")
    for k in res.keeps:
        print(f"  {fmt(words[k.w_start].start)} → {fmt(words[k.w_end].end)}  {DOT[k.confidence]}  lines={k.provenance}"
              f"  «{words[k.w_start].text} … {words[k.w_end].text}»")
    print("Protected:", [(fmt(words[a].start), fmt(words[b].end), ln) for a, b, ln in res.protected])
    print("Inserts:", [(i.asset_key, i.position, fmt(words[i.at_word].start) if i.at_word is not None else None) for i in res.inserts])
    print("Markers:", [(m.category, fmt(words[m.at_word].start) if m.at_word is not None else None, m.note) for m in res.markers])
    if res.unresolved:
        print("Unresolved report lines:", res.unresolved)

    summary = {"semantics": res.semantics, "drift": res.drift,
               "confidence_counts": {c: sum(1 for s in res.snaps if s.confidence == c) for c in DOT}}
    if args.expect:
        exp = json.loads(args.expect.read_text(encoding="utf-8"))
        ok, wrong_green, rows = 0, 0, []
        for s in res.snaps:
            if s.anchor.key not in exp:
                continue
            lo, hi = exp[s.anchor.key]
            hit = s.time is not None and lo <= s.time <= hi
            ok += hit
            wrong_green += (not hit and s.confidence == "green")
            rows.append((s.anchor.key, hit, s.confidence))
        summary.update({"anchors_checked": len(rows), "correct": ok, "wrong_but_green": wrong_green,
                        "misses": [r for r in rows if not r[1]]})
    print("\nSUMMARY", json.dumps(summary, ensure_ascii=False))
    if args.out:
        args.out.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
