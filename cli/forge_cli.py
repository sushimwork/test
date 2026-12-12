"""AdversaryForge offline CLI.

Examples:
    python -m cli.forge_cli --preset 1 --minimize --stress --report audit.md
    python -m cli.forge_cli --problem-type array --intended sol.cpp --candidates a.cpp b.py --constraints c.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict, List

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.engine import analyzer, generators, minimizer, presets, runner  # noqa: E402
from backend.engine.models import Constraints  # noqa: E402
from backend.engine.runner import ForgeError  # noqa: E402


def table(headers: List[str], rows: List[List[Any]], max_w: int = 44) -> str:
    def cut(x: Any) -> str:
        s = str(x).replace("\n", " ")
        return s if len(s) <= max_w else s[: max_w - 3] + "..."

    body = [[cut(c) for c in r] for r in rows]
    heads = [cut(h) for h in headers]
    widths = [max(len(heads[i]), *(len(r[i]) for r in body)) if body else len(heads[i]) for i in range(len(heads))]
    line = "+" + "+".join("-" * (w + 2) for w in widths) + "+"
    out = [line, "| " + " | ".join(h.ljust(widths[i]) for i, h in enumerate(heads)) + " |", line]
    for r in body:
        out.append("| " + " | ".join(c.ljust(widths[i]) for i, c in enumerate(r)) + " |")
    out.append(line)
    return "\n".join(out)


def heading(text: str) -> None:
    print("\n" + "=" * 78 + f"\n{text}\n" + "=" * 78)


def lang_of(path: str) -> str:
    return "python" if path.lower().endswith(".py") else "cpp"


def load_custom(args: argparse.Namespace) -> Dict[str, Any]:
    if not (args.intended and args.candidates and args.problem_type):
        raise SystemExit("custom mode needs --problem-type, --intended and --candidates")
    with open(args.intended, encoding="utf-8") as fh:
        code = fh.read()
    cons: Dict[str, Any] = {}
    if args.constraints:
        with open(args.constraints, encoding="utf-8") as fh:
            cons = json.load(fh)
    cands = []
    for i, path in enumerate(args.candidates, start=1):
        with open(path, encoding="utf-8") as fh:
            cands.append({"id": f"c{i}", "name": os.path.basename(path), "language": lang_of(path),
                          "misconception": "", "code": fh.read()})
    return {"problem_type": args.problem_type, "language": lang_of(args.intended), "intended_code": code,
            "constraints": cons or {"n_min": 1, "n_max": 100}, "candidates": cands, "timeout_s": args.timeout or 1.0,
            "stress_timeout_s": 1.5, "title": "custom"}


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="forge_cli", description="AdversaryForge offline adversarial test validator")
    ap.add_argument("--preset", type=int, choices=[1, 2, 3], help="run a built-in preset")
    ap.add_argument("--problem-type", choices=["array", "graph", "knapsack"])
    ap.add_argument("--intended", help="intended solution file (.cpp or .py)")
    ap.add_argument("--candidates", nargs="+", help="candidate solution files")
    ap.add_argument("--constraints", help="JSON file with constraint fields")
    ap.add_argument("--timeout", type=float, help="per-run time limit in seconds")
    ap.add_argument("--minimize", action="store_true", help="minimise one failing input per killed candidate")
    ap.add_argument("--stress", action="store_true", help="run the 5-tier stress test")
    ap.add_argument("--report", help="write a Markdown audit report to this path")
    args = ap.parse_args(argv)

    if args.preset:
        preset = next(p for p in presets.get_presets() if p["id"] == args.preset)
    else:
        preset = load_custom(args)
    pt = preset["problem_type"]
    cons = Constraints(**preset["constraints"])
    intended = {"language": preset["language"], "code": preset["intended_code"]}
    cands = preset["candidates"]
    timeout = args.timeout or preset.get("timeout_s", 1.0)

    print(f"AdversaryForge | {preset['title']} | domain={pt} | time limit {timeout}s")
    try:
        heading("1. INTENDED SOLUTION ANALYSIS")
        an = analyzer.analyze(intended["language"], intended["code"], pt)
        print("Assumptions requiring validation:")
        for a in an["assumptions"]:
            print(f"  - {a}")
        print()
        print(table(["Modeled incorrect approach", "Category", "Likelihood", "Strategies"],
                    [[m["name"], m["category"], m["likelihood"], ", ".join(m["recommended_strategies"])]
                     for m in an["modeled_misconceptions"]], 40))

        heading("2. DIFFERENTIAL KILL MATRIX")
        run = runner.run_suite(pt, cons, intended, cands, timeout)
        rows = []
        for t in run["tests"]:
            row = [t["name"], "valid" if t["constraint_valid"] else "INVALID"]
            for c in cands:
                cell = run["matrix"][t["id"]][c["id"]]
                row.append("N/A" if cell["verdict"] == "N/A" else (f"KILLED {cell['verdict']}" if cell["killed"] else "survived AC"))
            rows.append(row)
        print(table(["Test", "Constraints"] + [c["name"] for c in cands], rows, 30))
        rep = run["report"]
        print(f"\nKill score: {rep['kill_score_pct']}% | usable tests {rep['valid_tests']}/{rep['total_tests']}")
        print("Minimal covering set:", ", ".join(rep["minimal_covering_names"]) or "none")
        if rep["surviving_candidates"]:
            print("COVERAGE GAP, surviving candidates:", ", ".join(c["name"] for c in rep["surviving_candidates"]))
        print("\nMisconception coverage:")
        print(table(["Targeted misconception", "Status", "Killed"],
                    [[g["misconception"], g["status"], ", ".join(g["killed_candidates"]) or "-"] for g in rep["misconception_summary"]], 50))
        print("\nRecommendations:")
        for r in rep["recommendations"]:
            print(f"  - {r}")

        minimized: List[Dict[str, Any]] = []
        if args.minimize:
            heading("3. MINIMIZED COUNTEREXAMPLES")
            rows = []
            tests_by_id = {t["id"]: t for t in run["tests"]}
            for c in cands:
                killers = [tid for tid in tests_by_id if run["matrix"][tid][c["id"]]["killed"] and tests_by_id[tid]["usable"]
                           and run["matrix"][tid][c["id"]]["verdict"] != "CE"]
                if not killers:
                    continue
                tid = min(killers, key=lambda x: tests_by_id[x]["chars"])
                res = minimizer.minimize(pt, cons, intended, c, tests_by_id[tid]["input"], timeout)
                res["label"] = f"{tests_by_id[tid]['name']} vs {c['name']}"
                minimized.append(res)
                rows.append([c["name"], tests_by_id[tid]["name"], res["failure_kind"], res["original_chars"],
                             res["minimized_chars"], f"{res['reduction_pct']}%", res["constraint_valid"], res["evaluations"]])
            print(table(["Candidate", "From test", "Kind", "Chars before", "Chars after", "Reduction", "Valid", "Evals"], rows, 30))
            for m in minimized:
                print(f"\n[{m['label']}] minimal input:")
                print("    " + m["minimized_input"].strip().replace("\n", "\n    ")[:1500])

        stress = None
        if args.stress:
            heading("4. STRESS TIMINGS (ms)")
            stress = runner.run_stress(pt, cons, intended, cands, preset.get("stress_timeout_s", 1.5))
            rows = [[p["n"], f"{p['intended_ms']}"] + [f"{p['candidates'][c['id']]['ms']} {p['candidates'][c['id']]['verdict']}" for c in cands]
                    for p in stress["points"]]
            print(table(["N", "Intended"] + [c["name"] for c in cands], rows, 30))

        if args.report:
            md = runner.build_markdown(pt, run, cands, minimized or None, stress)
            with open(args.report, "w", encoding="utf-8") as fh:
                fh.write(md)
            print(f"\nWrote Markdown audit report to {args.report}")
    except ForgeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
