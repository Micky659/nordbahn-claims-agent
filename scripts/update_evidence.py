"""Re-record the agent and refresh everything CI needs, in one step. Run it whenever you change the agent.

    python scripts/update_evidence.py            # compares against origin/master
    python scripts/update_evidence.py --base main --repeats 3

1. records every case live          -> evidence/run.jsonl   (the cassette CI replays; secrets/PII scrubbed)
2. judges this run and the base run -> evidence/judgments.jsonl (CI judges offline, from this cache only)
3. if the agent regressed against the base branch, runs counterfactual blame -> evidence/blame.json

Needs DEEPSEEK_API_KEY. CI itself never calls a model.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN = "evidence/run.jsonl"
AGENT = "railclaim:handle_claim"
CASES = "cases/claims.jsonl"


def cg(*args: str) -> int:
    print("$ calibragate", " ".join(args), flush=True)
    return subprocess.call([sys.executable, "-m", "calibragate.cli", *args], cwd=ROOT)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="master", help="base branch the PR will be compared with")
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--skip-record", action="store_true", help="only refresh judgments and blame")
    args = ap.parse_args()
    if not os.environ.get("DEEPSEEK_API_KEY"):
        sys.exit("DEEPSEEK_API_KEY is not set")
    os.environ.setdefault("PYTHONPATH", str(ROOT))

    if not args.skip_record and cg("record", AGENT, "--cases", CASES, "--repeats", str(args.repeats),
                                   "--workers", str(args.workers), "--out", RUN):
        return 1

    base = ROOT / ".calibragate" / "baseline.jsonl"
    base.parent.mkdir(exist_ok=True)
    subprocess.call(["git", "fetch", "--quiet", "origin", args.base], cwd=ROOT)
    shown = subprocess.run(["git", "show", f"origin/{args.base}:{RUN}"], cwd=ROOT, capture_output=True)
    runs = [RUN]
    if shown.returncode == 0:
        base.write_bytes(shown.stdout)
        runs.insert(0, str(base.relative_to(ROOT)))
    else:
        print(f"(no {RUN} on origin/{args.base} yet: this run becomes the first baseline)")

    if cg("judge", *runs):
        return 1

    blame = ROOT / "evidence" / "blame.json"
    if len(runs) == 2:
        code = cg("eval", runs[0], RUN, "--offline", "--no-fail", "--json", ".calibragate/result.json")
        if code == 0:
            import json

            result = json.loads((ROOT / ".calibragate" / "result.json").read_text(encoding="utf-8"))
            verdict = result["verdict"]
            print(f"gate verdict against origin/{args.base}: {verdict}")
            # blame explains quality regressions (cases that pass on the base and fail here), not contract breaks
            if verdict == "REGRESSION" and result.get("case_status", {}).get("regressed"):
                return cg("blame", runs[0], RUN, "--agent", AGENT, "--cases", CASES, "--live",
                          "--json", str(blame.relative_to(ROOT)))
    blame.unlink(missing_ok=True)  # a blame file for other runs would be ignored anyway; keep the repo honest
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
