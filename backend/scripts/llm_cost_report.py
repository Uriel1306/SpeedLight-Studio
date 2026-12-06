"""Estimate the LLM token usage of a project from its call dumps in `.studio/llm/` (no key is ever in them).

  python scripts/llm_cost_report.py <project_dir> [--usd-per-mtok-in 0.30 --usd-per-mtok-out 2.50]

Tokens are estimated as chars/3 for Hebrew-heavy text (a deliberately conservative figure); real billing comes from the provider.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def report(project: Path, price_in: float, price_out: float) -> dict:
    calls = []
    for f in sorted((Path(project) / ".studio" / "llm").glob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        calls.append((d.get("model", "?"), (len(d.get("system", "")) + len(d.get("user", ""))) / 3, len(d.get("reply", "")) / 3))
    tin, tout = sum(c[1] for c in calls), sum(c[2] for c in calls)
    return {"calls": len(calls), "models": sorted({c[0] for c in calls}), "est_input_tokens": int(tin), "est_output_tokens": int(tout),
            "est_usd": round(tin / 1e6 * price_in + tout / 1e6 * price_out, 4)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--usd-per-mtok-in", type=float, default=0.30)
    ap.add_argument("--usd-per-mtok-out", type=float, default=2.50)
    a = ap.parse_args()
    print(json.dumps(report(Path(a.project), a.usd_per_mtok_in, a.usd_per_mtok_out), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
