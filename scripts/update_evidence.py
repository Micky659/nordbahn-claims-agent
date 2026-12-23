"""Re-record the agent and refresh everything CI needs, in one step. Run it whenever you change the agent.

    python scripts/update_evidence.py            # compares against origin/master
    python scripts/update_evidence.py --base main --repeats 3

1. records every case live          -> the orphan branch calibragate/data (secrets/PII scrubbed), and
                                       evidence/run.ref, one line that pins that recording by its digest
2. judges this run and the base run -> evidence/judgments.jsonl (CI judges offline, from this cache only)
3. if the agent regressed against the base branch, runs counterfactual blame -> evidence/blame.json

Then push both: `calibragate store push` (the recording) and your commit (evidence/).

Needs DEEPSEEK_API_KEY. CI itself never calls a model.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN = ".calibragate/run.jsonl"  # local only
REF = "evidence/run.ref"
AGENT_FILES = ["railclaim", "cases"]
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

    base = ROOT / ".calibragate" / "baseline.ref"
    base.parent.mkdir(exist_ok=True)
    cg("store", "pull")
    if not args.skip_record:
        if cg("record", AGENT, "--cases", CASES, "--repeats", str(args.repeats), "--workers", str(args.workers),
              "--out", RUN):
            return 1
        if cg("store", "put", RUN, "--paths", *AGENT_FILES, "--ref", REF):
            return 1

    subprocess.call(["git", "fetch", "--quiet", "origin", args.base], cwd=ROOT)
    shown = subprocess.run(["git", "show", f"origin/{args.base}:{REF}"], cwd=ROOT, capture_output=True)
    runs = [REF]
    if shown.returncode == 0:
        base.write_bytes(shown.stdout)
        runs.insert(0, str(base.relative_to(ROOT)))
    else:
        print(f"(no {REF} on origin/{args.base} yet: this run becomes the first baseline)")

    if cg("judge", *runs):
        return 1

    blame = ROOT / "evidence" / "blame.json"
    if len(runs) == 2:
        code = cg("eval", runs[0], REF, "--offline", "--no-fail", "--json", ".calibragate/result.json")
        if code == 0:
            import json

            result = json.loads((ROOT / ".calibragate" / "result.json").read_text(encoding="utf-8"))
            verdict = result["verdict"]
            print(f"gate verdict against origin/{args.base}: {verdict}")
            # blame explains quality regressions (cases that pass on the base and fail here), not contract breaks
            if verdict == "REGRESSION" and result.get("case_status", {}).get("regressed"):
                return cg("blame", runs[0], REF, "--agent", AGENT, "--cases", CASES, "--live",
                          "--json", str(blame.relative_to(ROOT)))
    blame.unlink(missing_ok=True)  # a blame file for other runs would be ignored anyway; keep the repo honest
    print("\nNow push the recording (`calibragate store push`) and commit evidence/.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
