"""M0: dry-run the verbatim Episode 81 rough-cut report (PRD v3 Appendix A) through lexer → executor.

There is no Episode 81 transcript on this machine, so the executor runs against a MOCK transcript built from
the report's own quotes: placed at the report times + a constant clock drift, written the way speech/ASR would
produce them (elongations collapsed, glued words split, laughter dropped), separated by filler words, plus
two false-start retakes. This validates parsing and the KeepInterval plumbing end to end; it says nothing
about ASR quality (that is measured by bench_asr.py on real audio).

  python spikes/dry_run_ep81.py [--report tests/golden/fixtures/ep81_report.txt] [--drift 4.3]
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

ASSETS = {"intro": ["פתיח"], "meunyan_beat": ["ביט מעוניין"]}
SPONSORS = ("סופר פארם", "הסתדרות", "ביחד")
SPOKEN = {  # editor spelling → what was actually said / what ASR writes
    "כעעןןןן": "כן", "סוסוסוסופר": "סופר", "וואאו": "וואו", "חחחח": "",
    "ישראלקליי": "ישראל קליי", "ההסתדרותקליי": "ההסתדרות קליי", "להסתדרותקלה": "להסתדרות קלה",
    "פארם״": "פארם",
}
WORD_SEC = 0.33


def spoken(q: str) -> list[str]:
    out = []
    for w in q.replace("…", " ").replace("?", " ").split():
        w = SPOKEN.get(w, w)
        out += w.split()
    return out


def fmt(t: float | None) -> str:
    if t is None:
        return "  —   "
    t = max(0.0, t)
    return f"{int(t // 3600):d}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def mock_transcript(cmds, drift: float) -> list[Word]:
    events = []  # (time, words, "start"|"end")
    for c in cmds:
        if c.action != "keep":
            continue
        if c.quote_in is not None and c.t_in is not None:
            events.append((c.t_in + drift, spoken(c.quote_in), "start"))
        if c.quote_out is not None and c.t_out is not None:
            events.append((c.t_out + drift, spoken(c.quote_out), "end"))
    # two retakes: a false start of the same opening line a few seconds earlier (keep must choose the last take)
    retakes = [e for e in events if e[2] == "start"][1:3]
    events += [(t - 6.0, ws[:3], "start") for t, ws, _ in retakes]
    events.sort(key=lambda e: e[0] - (len(e[1]) * WORD_SEC if e[2] == "end" else 0))

    words: list[Word] = []
    t = 0.0
    filler = 0

    def add(text: str) -> None:
        nonlocal t
        words.append(Word(len(words), text, round(t, 3), round(t + WORD_SEC - 0.05, 3)))
        t += WORD_SEC

    for at, ws, kind in events:
        begin = at if kind == "start" else at - len(ws) * WORD_SEC
        while t + WORD_SEC <= begin:
            add(f"filler{filler}")
            filler += 1
        for w in ws:
            add(w)
    for _ in range(60):
        add(f"filler{filler}")
        filler += 1
    return words


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    root = Path(__file__).resolve().parents[1]
    ap.add_argument("--report", type=Path, default=root / "tests/golden/fixtures/ep81_report.txt")
    ap.add_argument("--drift", type=float, default=4.3)
    ap.add_argument("--out", type=Path, default=root / "spikes/out/dry_run_ep81.json")
    args = ap.parse_args()

    cmds = structure(load_report(args.report), ASSETS, sponsor_terms=SPONSORS)
    print("== parsed commands")
    for c in cmds:
        lines = f"{c.line_no}" + (f"-{c.line_no_end}" if c.line_no_end else "")
        print(f"L{lines:<7} {c.action:<12} {fmt(c.t_in)} → {fmt(c.t_out)}  in=«{c.quote_in or ''}» "
              f"out=«{c.quote_out or ''}» asset={c.asset_key or ''} pos={c.position or ''} "
              f"slot={c.asset_slot or ''} tags={','.join(c.tags)}")

    words = mock_transcript(cmds, args.drift)
    res = execute(cmds, words)
    d = res.drift["drift_sec"]
    print(f"\n== executor: semantics={res.semantics} drift={d:+.2f}s (true {args.drift:+.2f}s, "
          f"{res.drift['drift_samples']} samples), mock transcript {len(words)} words")
    worst_err = 0.0
    keeps_out = []
    by_line = {c.line_no: c for c in cmds}
    for k in res.keeps:
        c = by_line[k.provenance[0]]
        a, b = words[k.w_start].start - d, words[k.w_end].end - d
        err_in = abs(a - c.t_in) if c.t_in is not None else 0.0
        err_out = abs(b - c.t_out) if c.t_out is not None else 0.0
        worst_err = max(worst_err, err_in, err_out)
        keeps_out.append({"lines": k.provenance, "start": round(a, 2), "end": round(b, 2), "conf": k.confidence,
                          "tags": k.tags, "first_word": words[k.w_start].text, "last_word": words[k.w_end].text})
        print(f"  keep L{'/'.join(map(str, k.provenance)):<8} {fmt(a)} → {fmt(b)}  {k.confidence:<6} "
              f"«{words[k.w_start].text} … {words[k.w_end].text}» {','.join(k.tags)}")
    for i in res.inserts:
        print(f"  insert {i.asset_key:<13} {i.position:<10} at word {i.at_word} "
              f"(~{fmt(words[i.at_word].start - d) if i.at_word is not None else '—'}) slot={i.slot} L{i.line_no}")
    for m in res.markers:
        print(f"  marker [{m.category}] L{m.line_no} at ~{fmt(words[m.at_word].start - d) if m.at_word is not None else '—'}"
              f"  {m.note}")
    for (x, y, lines) in res.sponsor_blocks:
        print(f"  SPONSOR BLOCK {fmt(words[x].start - d)} → {fmt(words[y].end - d)} lines {lines}")
    confs = [s.confidence for s in res.snaps]
    summary = {
        "commands": {a: sum(c.action == a for c in cmds) for a in ("keep", "cut", "insert_asset", "marker",
                                                                     "sponsor", "note")},
        "keeps": len(res.keeps), "inserts": len(res.inserts), "markers": len(res.markers),
        "sponsor_blocks": [(round(words[x].start - d, 1), round(words[y].end - d, 1)) for x, y, _ in res.sponsor_blocks],
        "anchors": len(confs), "green": confs.count("green"), "yellow": confs.count("yellow"), "red": confs.count("red"),
        "unresolved_lines": res.unresolved, "drift_est": d, "worst_boundary_error_sec": round(worst_err, 2),
        "keep_intervals": keeps_out,
    }
    print("\n== summary", json.dumps({k: v for k, v in summary.items() if k != "keep_intervals"}, ensure_ascii=False))
    args.out.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
