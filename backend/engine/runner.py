"""C++17 / Python 3 executor, differential suite, stress runner and report builder.

All verdicts and timings come from real subprocess execution. Compiled C++
binaries are cached by SHA-256 of their source under /tmp/forge_cache.
"""
from __future__ import annotations

import hashlib
import os
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from . import analyzer, generators
from .models import Constraints
from .security import check_code, make_preexec

CACHE_DIR = os.environ.get("FORGE_CACHE", os.path.join(tempfile.gettempdir(), "forge_cache"))
MAX_OUTPUT_BYTES = 512 * 1024
COMPILE_TIMEOUT_S = 8
CELL_OUTPUT_CHARS = 4000
CELL_ERROR_CHARS = 1500

_locks_guard = threading.Lock()
_compile_locks: Dict[str, threading.Lock] = {}


class ForgeError(Exception):
    """User-facing error (e.g. the intended solution does not compile)."""


@dataclass
class Program:
    language: str
    argv: Optional[List[str]]
    ce_message: str = ""

    @property
    def ok(self) -> bool:
        return self.argv is not None


def _ensure_cache() -> None:
    os.makedirs(CACHE_DIR, exist_ok=True)


def _sha(language: str, code: str) -> str:
    return hashlib.sha256((language + "\0" + code).encode("utf-8")).hexdigest()


def _kill_group(proc: subprocess.Popen) -> None:
    try:
        if platform.system() == "Windows":
            proc.kill()
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.kill()
        except Exception:
            pass


def _clean_compiler_output(text: str, src_path: str) -> str:
    text = text.replace(src_path, "solution.cpp").replace(CACHE_DIR + os.sep, "")
    return text.strip()[:2000]


def compile_cpp(code: str) -> Tuple[Optional[str], str]:
    """Compile C++17 source (cached). Returns (binary_path, error_message)."""
    if shutil.which("g++") is None:
        return None, "g++ was not found on this machine"
    _ensure_cache()
    h = _sha("cpp", code)
    binary = os.path.join(CACHE_DIR, h)
    if os.path.isfile(binary) and os.access(binary, os.X_OK):
        return binary, ""
    with _locks_guard:
        lock = _compile_locks.setdefault(h, threading.Lock())
    with lock:
        if os.path.isfile(binary) and os.access(binary, os.X_OK):
            return binary, ""
        src = os.path.join(CACHE_DIR, h + ".cpp")
        tmp_bin = os.path.join(CACHE_DIR, f"{h}.{os.getpid()}.{threading.get_ident()}.tmp")
        with open(src, "w", encoding="utf-8") as fh:
            fh.write(code)
        cmd = ["g++", "-O2", "-std=c++17", "-pipe", "-fmax-errors=5", src, "-o", tmp_bin]
        try:
            proc = subprocess.Popen(
                cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                start_new_session=True, text=True, errors="replace")
        except OSError as e:
            return None, f"Could not start g++: {e}"
        try:
            _, err = proc.communicate(timeout=COMPILE_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            _kill_group(proc)
            proc.communicate()
            return None, f"Compilation timed out after {COMPILE_TIMEOUT_S}s"
        if proc.returncode != 0:
            try:
                os.remove(tmp_bin)
            except OSError:
                pass
            return None, _clean_compiler_output(err, src) or "Compilation failed"
        os.replace(tmp_bin, binary)
        os.chmod(binary, 0o755)
        return binary, ""


def prepare_program(language: str, code: str) -> Program:
    ok, msg = check_code(language, code)
    if not ok:
        return Program(language, None, msg)
    if language == "cpp":
        binary, err = compile_cpp(code)
        return Program(language, [binary] if binary else None, err)
    _ensure_cache()
    path = os.path.join(CACHE_DIR, _sha("python", code) + ".py")
    if not os.path.isfile(path):
        tmp = path + f".{threading.get_ident()}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(code)
        os.replace(tmp, path)
    return Program(language, [sys.executable, "-I", "-B", path])


def _child_env() -> Dict[str, str]:
    return {"PATH": "/usr/local/bin:/usr/bin:/bin", "PYTHONHASHSEED": "0",
            "PYTHONDONTWRITEBYTECODE": "1", "LC_ALL": "C.UTF-8"}


def execute(program: Program, input_text: str, timeout_s: float) -> Dict[str, Any]:
    """Run a prepared program once. Returns verdict OK/TLE/RE/CE, runtime_ms, stdout, stderr."""
    if not program.ok:
        return {"verdict": "CE", "runtime_ms": 0.0, "stdout": "", "stderr": program.ce_message}
    _ensure_cache()
    out_buf: List[bytes] = []
    err_buf: List[bytes] = []
    done = threading.Event()
    state = {"overflow": False, "t_end": None}

    t0 = time.perf_counter()
    try:
        proc = subprocess.Popen(
            program.argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            start_new_session=True, preexec_fn=make_preexec(timeout_s), env=_child_env(),
            cwd=CACHE_DIR, bufsize=0)
    except OSError as e:
        return {"verdict": "RE", "runtime_ms": 0.0, "stdout": "", "stderr": f"Failed to start: {e}"}

    def drain(stream, buf: List[bytes], cap: int) -> None:
        total = 0
        try:
            while True:
                chunk = stream.read(65536)
                if not chunk:
                    break
                if total < cap:
                    buf.append(chunk[: cap - total])
                total += len(chunk)
                if total > cap and not state["overflow"]:
                    state["overflow"] = True
                    done.set()
                    break
        except (OSError, ValueError):
            pass

    def feed() -> None:
        try:
            view = memoryview(input_text.encode("utf-8"))
            while len(view):
                written = proc.stdin.write(view)
                if not written:
                    break
                view = view[written:]
        except (BrokenPipeError, OSError, ValueError):
            pass
        finally:
            try:
                proc.stdin.close()
            except Exception:
                pass

    def waiter() -> None:
        proc.wait()
        state["t_end"] = time.perf_counter()
        done.set()

    threads = [
        threading.Thread(target=drain, args=(proc.stdout, out_buf, MAX_OUTPUT_BYTES), daemon=True),
        threading.Thread(target=drain, args=(proc.stderr, err_buf, 64 * 1024), daemon=True),
        threading.Thread(target=feed, daemon=True),
        threading.Thread(target=waiter, daemon=True),
    ]
    for t in threads:
        t.start()

    finished = done.wait(timeout_s)
    timed_out = not finished
    if timed_out or state["overflow"] or proc.poll() is None:
        _kill_group(proc)
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        _kill_group(proc)
    for t in threads:
        t.join(timeout=1.0)
    t_end = state["t_end"] or time.perf_counter()
    runtime_ms = round((t_end - t0) * 1000.0, 2)
    stdout = b"".join(out_buf).decode("utf-8", errors="replace")
    stderr = b"".join(err_buf).decode("utf-8", errors="replace")
    rc = proc.returncode

    if timed_out:
        return {"verdict": "TLE", "runtime_ms": round(timeout_s * 1000.0, 2), "stdout": stdout, "stderr": "Time limit exceeded"}
    if state["overflow"]:
        return {"verdict": "RE", "runtime_ms": runtime_ms, "stdout": stdout, "stderr": "Output limit exceeded (512 KB)"}
    if rc == -getattr(signal, "SIGXCPU", 24):
        return {"verdict": "TLE", "runtime_ms": runtime_ms, "stdout": stdout, "stderr": "CPU time limit exceeded"}
    if rc != 0:
        if rc is not None and rc < 0:
            try:
                sig = signal.Signals(-rc).name
            except ValueError:
                sig = str(-rc)
            stderr = (stderr + f"\nTerminated by signal {sig}").strip()
        else:
            stderr = (stderr + f"\nExit code {rc}").strip()
        return {"verdict": "RE", "runtime_ms": runtime_ms, "stdout": stdout, "stderr": stderr[-CELL_ERROR_CHARS:]}
    return {"verdict": "OK", "runtime_ms": runtime_ms, "stdout": stdout, "stderr": stderr[-CELL_ERROR_CHARS:]}


def run_solution(language: str, code: str, input_text: str, timeout_s: float = 1.0) -> Dict[str, Any]:
    return execute(prepare_program(language, code), input_text, timeout_s)


def same_tokens(a: str, b: str) -> bool:
    return a.split() == b.split()


def judge(intended: Dict[str, Any], cand: Dict[str, Any]) -> str:
    v = cand["verdict"]
    if v != "OK":
        return v
    return "AC" if same_tokens(intended["stdout"], cand["stdout"]) else "WA"


def _clip(text: str, n: int) -> str:
    return text if len(text) <= n else text[:n] + f"\n... [{len(text) - n} more chars]"


# --------------------------------------------------------------- suite run
def run_suite(problem_type: str, constraints: Constraints, intended: Dict[str, str],
              candidates: List[Dict[str, str]], timeout_s: float = 1.0) -> Dict[str, Any]:
    intended_prog = prepare_program(intended["language"], intended["code"])
    if not intended_prog.ok:
        raise ForgeError(f"Intended solution failed to build: {intended_prog.ce_message}")
    cand_progs = {c["id"]: prepare_program(c["language"], c["code"]) for c in candidates}

    tests = generators.generate_tests(problem_type, constraints)
    matrix: Dict[str, Dict[str, Dict[str, Any]]] = {}
    usable: List[str] = []

    for t in tests:
        tid = str(t["id"])
        t["expected_output"] = ""
        t["intended_verdict"] = "SKIP"
        t["intended_ms"] = 0.0
        skip_reason = ""
        if not t["constraint_valid"]:
            skip_reason = f"Test violates constraints: {t['constraint_note']}"
        else:
            res = execute(intended_prog, str(t["input"]), timeout_s)
            t["intended_verdict"] = res["verdict"]
            t["intended_ms"] = res["runtime_ms"]
            if res["verdict"] == "OK":
                t["expected_output"] = res["stdout"].strip()
                usable.append(tid)
            else:
                skip_reason = f"Intended solution returned {res['verdict']} on this test: {res['stderr'][:200]}"
        t["usable"] = tid in usable
        t["skip_reason"] = skip_reason
        row: Dict[str, Dict[str, Any]] = {}
        for c in candidates:
            cid = c["id"]
            if skip_reason:
                row[cid] = {"verdict": "N/A", "runtime_ms": 0.0, "output": "", "error": skip_reason, "killed": False}
                continue
            res = execute(cand_progs[cid], str(t["input"]), timeout_s)
            v = res["verdict"] if res["verdict"] != "OK" else ("AC" if same_tokens(t["expected_output"], res["stdout"]) else "WA")
            row[cid] = {
                "verdict": v,
                "runtime_ms": res["runtime_ms"],
                "output": _clip(res["stdout"].strip(), CELL_OUTPUT_CHARS),
                "error": _clip(res["stderr"].strip(), CELL_ERROR_CHARS),
                "killed": v in ("WA", "TLE", "RE", "CE"),
            }
        matrix[tid] = row

    report = build_report(problem_type, tests, matrix, candidates, cand_progs)
    analysis = analyzer.analyze(intended["language"], intended["code"], problem_type)
    return {"tests": tests, "matrix": matrix, "report": report, "analysis": analysis}


def build_report(problem_type: str, tests: List[Dict[str, Any]], matrix: Dict[str, Dict[str, Dict[str, Any]]],
                 candidates: List[Dict[str, str]], cand_progs: Dict[str, Program]) -> Dict[str, Any]:
    usable = [str(t["id"]) for t in tests if t.get("usable")]
    names = {str(t["id"]): str(t["name"]) for t in tests}
    chars = {str(t["id"]): int(t.get("chars", 0)) for t in tests}
    valid_cands = [c for c in candidates if cand_progs[c["id"]].ok]
    invalid_cands = [c for c in candidates if not cand_progs[c["id"]].ok]

    kills: Dict[str, List[str]] = {c["id"]: [tid for tid in usable if matrix[tid][c["id"]]["killed"]] for c in valid_cands}
    killed_c = [c for c in valid_cands if kills[c["id"]]]
    surviving = [c for c in valid_cands if not kills[c["id"]]]
    score = round(100.0 * len(killed_c) / len(valid_cands), 1) if valid_cands else 0.0

    # Greedy set cover over killed candidates.
    uncovered = {c["id"] for c in killed_c}
    cover_sets = {tid: {c["id"] for c in killed_c if tid in kills[c["id"]]} for tid in usable}
    cover: List[str] = []
    while uncovered:
        best = max(usable, key=lambda tid: (len(cover_sets[tid] & uncovered), -chars[tid], -usable.index(tid)))
        gain = cover_sets[best] & uncovered
        if not gain:
            break
        cover.append(best)
        uncovered -= gain
    killers = [tid for tid in usable if cover_sets[tid]]
    redundant = [tid for tid in killers if tid not in cover]
    weak = [tid for tid in usable if not cover_sets[tid]]

    # Misconception summary: group tests by targeted misconception.
    groups: Dict[str, Dict[str, Any]] = {}
    for t in tests:
        key = str(t["targeted_misconception"])
        g = groups.setdefault(key, {"misconception": key, "tests": [], "killed_candidates": [], "valid_tests": 0})
        g["tests"].append(str(t["id"]))
        if t.get("usable"):
            g["valid_tests"] += 1
            for c in valid_cands:
                if str(t["id"]) in kills[c["id"]] and c["name"] not in g["killed_candidates"]:
                    g["killed_candidates"].append(c["name"] or c["id"])
    summary = []
    for g in groups.values():
        g["status"] = ("EXPOSED" if g["killed_candidates"] else
                       ("NO VALID TEST" if g["valid_tests"] == 0 else "NOT EXPOSED BY ANY CANDIDATE"))
        summary.append(g)

    recs: List[str] = []
    for c in surviving:
        m = analyzer.match_misconception(problem_type, f"{c['name']} {c['misconception']}")
        strat = m.get("recommended_strategies", []) if m else []
        extra = f" Strengthen or add tests for: {', '.join(strat)}." if strat else " Add a test that targets this flaw directly."
        recs.append(f"Coverage gap: candidate '{c['name'] or c['id']}' passed all {len(usable)} valid tests "
                    f"(stated flaw: {c['misconception'] or 'n/a'}).{extra}")
    for c in invalid_cands:
        recs.append(f"Candidate '{c['name'] or c['id']}' did not build ({cand_progs[c['id']].ce_message[:160]}) "
                    f"and is excluded from the kill score.")
    for t in tests:
        if not t.get("usable"):
            recs.append(f"Test '{t['name']}' was not usable: {t.get('skip_reason', 'unknown reason')}. "
                        f"Adjust the constraints or the generator so it is legal.")
    if weak and valid_cands:
        recs.append("Tests that killed no candidate (regression value only, no discriminating power against the "
                    f"current candidates): {', '.join(names[t] for t in weak)}.")
    if redundant:
        recs.append(f"Redundant tests (the minimal covering set already achieves the same kill score): "
                    f"{', '.join(names[t] for t in redundant)}. Keep them for regression, but they add no extra kills.")
    verdicts_seen = {matrix[tid][c["id"]]["verdict"] for tid in usable for c in valid_cands if matrix[tid][c["id"]]["killed"]}
    if valid_cands and "TLE" not in verdicts_seen:
        recs.append("No candidate was killed by a time limit. Add maximum-size tests if the intended complexity "
                    "must be separated from slower approaches.")
    if valid_cands and not surviving and killed_c:
        recs.append("Every supplied candidate was killed. Add more diverse candidates (random-mutation, "
                    "heuristic and almost-correct variants) to keep probing the suite.")
    if not valid_cands:
        recs.append("No buildable candidates were supplied; add at least one candidate solution.")

    return {
        "total_tests": len(tests),
        "valid_tests": len(usable),
        "kill_score_pct": score,
        "killed_candidates": [{"id": c["id"], "name": c["name"], "killed_by": kills[c["id"]]} for c in killed_c],
        "surviving_candidates": [{"id": c["id"], "name": c["name"], "misconception": c["misconception"]} for c in surviving],
        "invalid_candidates": [{"id": c["id"], "name": c["name"], "error": cand_progs[c["id"]].ce_message} for c in invalid_cands],
        "minimal_covering_tests": cover,
        "minimal_covering_names": [names[t] for t in cover],
        "redundant_tests": redundant,
        "weak_tests": weak,
        "misconception_summary": summary,
        "recommendations": recs,
    }


# ----------------------------------------------------------------- stress
def run_stress(problem_type: str, constraints: Constraints, intended: Dict[str, str],
               candidates: List[Dict[str, str]], timeout_s: float = 1.5) -> Dict[str, Any]:
    intended_prog = prepare_program(intended["language"], intended["code"])
    if not intended_prog.ok:
        raise ForgeError(f"Intended solution failed to build: {intended_prog.ce_message}")
    cand_progs = {c["id"]: prepare_program(c["language"], c["code"]) for c in candidates}
    points: List[Dict[str, Any]] = []
    for n, text in generators.generate_stress(problem_type, constraints):
        ok, note = generators.validate_input(problem_type, constraints, text)
        if not ok:
            continue
        ires = execute(intended_prog, text, timeout_s)
        cands: Dict[str, Dict[str, Any]] = {}
        for c in candidates:
            cres = execute(cand_progs[c["id"]], text, timeout_s)
            if ires["verdict"] != "OK":
                v = cres["verdict"] if cres["verdict"] != "OK" else "N/A"
            else:
                v = judge(ires, cres)
            cands[c["id"]] = {"ms": cres["runtime_ms"], "verdict": v}
        points.append({"n": n, "chars": len(text), "intended_ms": ires["runtime_ms"],
                       "intended_verdict": ires["verdict"] if ires["verdict"] != "OK" else "AC",
                       "candidates": cands})
    return {"points": points}


# ---------------------------------------------------------------- markdown
def _md(s: Any) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def build_markdown(problem_type: str, run: Dict[str, Any], candidates: List[Dict[str, str]],
                   minimized: Optional[List[Dict[str, Any]]] = None,
                   stress: Optional[Dict[str, Any]] = None) -> str:
    rep, tests, matrix = run["report"], run["tests"], run["matrix"]
    an = run.get("analysis") or {}
    L: List[str] = []
    L.append("# AdversaryForge Audit Report\n")
    L.append(f"Problem domain: **{problem_type}**  ")
    L.append(f"Tests generated: **{rep['total_tests']}**, usable (constraint-valid and executed): **{rep['valid_tests']}**  ")
    L.append(f"Suite kill score: **{rep['kill_score_pct']}%** of candidates killed by at least one valid test\n")
    if an:
        L.append("## Intended solution analysis\n")
        L.append("### Assumptions requiring validation\n")
        for a in an.get("assumptions", []):
            L.append(f"- {a}")
        L.append("\n### Modeled incorrect approaches\n")
        for m in an.get("modeled_misconceptions", []):
            L.append(f"- **{m['name']}** ({m['category']}, likelihood {m.get('likelihood', 'n/a')}): {m['flaw']} "
                     f"Strategies: {', '.join(m['recommended_strategies'])}")
        L.append("")
    L.append("## Adversarial tests\n")
    L.append("| ID | Test | Constraint valid | Targeted misconception | Why it breaks |")
    L.append("|---|---|---|---|---|")
    for t in tests:
        L.append(f"| {t['id']} | {_md(t['name'])} | {'yes' if t['constraint_valid'] else 'NO: ' + _md(t['constraint_note'])} | "
                 f"{_md(t['targeted_misconception'])} | {_md(t['explanation'])} |")
    L.append("\n## Kill matrix\n")
    head = "| Test | " + " | ".join(_md(c["name"] or c["id"]) for c in candidates) + " |"
    L.append(head)
    L.append("|---|" + "---|" * len(candidates))
    for t in tests:
        cells = []
        for c in candidates:
            cell = matrix[str(t["id"])][c["id"]]
            if cell["verdict"] == "N/A":
                cells.append("N/A")
            elif cell["killed"]:
                cells.append(f"KILLED {cell['verdict']} ({cell['runtime_ms']} ms)")
            else:
                cells.append(f"SURVIVED AC ({cell['runtime_ms']} ms)")
        L.append(f"| {_md(t['name'])} | " + " | ".join(cells) + " |")
    L.append("\n## Test effectiveness\n")
    L.append(f"- Kill score: **{rep['kill_score_pct']}%**")
    L.append(f"- Minimal covering test set (greedy set cover): "
             f"{', '.join(rep['minimal_covering_names']) if rep['minimal_covering_names'] else 'none (nothing was killed)'}")
    L.append(f"- Redundant killer tests: {len(rep['redundant_tests'])}; tests that killed nothing: {len(rep['weak_tests'])}")
    if rep["surviving_candidates"]:
        L.append("\n### Uncovered weaknesses (surviving candidates)\n")
        for c in rep["surviving_candidates"]:
            L.append(f"- **{c['name'] or c['id']}** passed every valid test. Flaw: {c['misconception'] or 'n/a'}")
    else:
        L.append("\nNo candidate survived the suite.")
    L.append("\n### Misconception coverage\n")
    for g in rep["misconception_summary"]:
        L.append(f"- {g['misconception']}: **{g['status']}** (tests: {', '.join(g['tests'])}; "
                 f"killed: {', '.join(g['killed_candidates']) or 'none'})")
    L.append("\n### Recommendations\n")
    for r in rep["recommendations"] or ["No further recommendations."]:
        L.append(f"- {r}")
    if minimized:
        L.append("\n## Minimised counterexamples\n")
        for mz in minimized:
            L.append(f"### {_md(mz.get('label', 'counterexample'))}\n")
            L.append(f"Reduced from {mz['original_chars']} to {mz['minimized_chars']} characters "
                     f"({mz['reduction_pct']}% smaller), constraint valid: {mz['constraint_valid']}.\n")
            L.append("```text\n" + str(mz["minimized_input"]).strip() + "\n```")
    if stress and stress.get("points"):
        L.append("\n## Stress timings (ms)\n")
        cols = [c for c in candidates]
        L.append("| N | Intended | " + " | ".join(_md(c["name"] or c["id"]) for c in cols) + " |")
        L.append("|---|---|" + "---|" * len(cols))
        for p in stress["points"]:
            cells = [f"{p['candidates'][c['id']]['ms']} ({p['candidates'][c['id']]['verdict']})" for c in cols]
            L.append(f"| {p['n']} | {p['intended_ms']} | " + " | ".join(cells) + " |")
    L.append("")
    return "\n".join(L)
