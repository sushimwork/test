"""Type-aware failure minimisation: structural ddmin + numeric shrinking.

A shrunk input is accepted only if it (1) passes validate_input, (2) is still
accepted by the intended solution and (3) still reproduces the SAME kind of
failure of the candidate (WA / TLE / RE). At most `max_evals` oracle
evaluations are performed (each = one run of intended + one of the candidate).
"""
from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import generators as G
from .models import Constraints
from .runner import ForgeError, execute, prepare_program, same_tokens

TEXT_CLIP = 20000


class _Budget(Exception):
    pass


def _clip(text: str) -> str:
    return text if len(text) <= TEXT_CLIP else text[:TEXT_CLIP] + f"\n... [{len(text) - TEXT_CLIP} more chars]"


class _Oracle:
    def __init__(self, problem_type: str, constraints: Constraints, intended: Dict[str, str],
                 candidate: Dict[str, str], timeout_s: float, max_evals: int, time_budget_s: float) -> None:
        self.pt, self.c, self.timeout = problem_type, constraints, timeout_s
        self.iprog = prepare_program(intended["language"], intended["code"])
        if not self.iprog.ok:
            raise ForgeError(f"Intended solution failed to build: {self.iprog.ce_message}")
        self.cprog = prepare_program(candidate["language"], candidate["code"])
        if not self.cprog.ok:
            raise ForgeError(f"Candidate failed to build: {self.cprog.ce_message}")
        self.max_evals, self.evals = max_evals, 0
        self.deadline = time.monotonic() + time_budget_s
        self.cache: Dict[str, Tuple[bool, str, str]] = {}
        self.kind = ""

    def _run(self, text: str) -> Tuple[Optional[str], str, str]:
        ires = execute(self.iprog, text, self.timeout)
        if ires["verdict"] != "OK":
            return None, "", ""
        cres = execute(self.cprog, text, self.timeout)
        iout = ires["stdout"].strip()
        if cres["verdict"] == "TLE":
            return "TLE", iout, "(time limit exceeded)"
        if cres["verdict"] == "RE":
            return "RE", iout, "(runtime error) " + cres["stderr"].strip()[:200]
        if cres["verdict"] != "OK":
            return None, iout, ""
        cout = cres["stdout"].strip()
        return ("WA" if not same_tokens(iout, cout) else "AC"), iout, cout

    def baseline(self, text: str) -> Tuple[str, str]:
        ok, note = G.validate_input(self.pt, self.c, text)
        if not ok:
            raise ForgeError(f"failing_input violates the constraints: {note}")
        kind, iout, cout = self._run(text)
        if kind is None:
            raise ForgeError("The intended solution does not produce a valid answer on failing_input")
        if kind == "AC":
            raise ForgeError("failing_input does not reproduce a mismatch: the candidate agrees with the intended solution")
        self.kind = kind
        self.cache[text] = (True, iout, cout)
        return iout, cout

    def test(self, text: str) -> Tuple[bool, str, str]:
        if text in self.cache:
            return self.cache[text]
        ok, _ = G.validate_input(self.pt, self.c, text)
        if not ok:
            self.cache[text] = (False, "", "")
            return self.cache[text]
        if self.evals >= self.max_evals or time.monotonic() > self.deadline:
            raise _Budget()
        self.evals += 1
        kind, iout, cout = self._run(text)
        res = (kind == self.kind, iout, cout)
        self.cache[text] = res
        return res


def _size(problem_type: str, text: str) -> int:
    if problem_type == "array":
        a = G.parse_array(text)
        return len(a) if a is not None else 0
    if problem_type == "graph":
        g = G.parse_graph(text)
        return (g[0] + len(g[1])) if g else 0
    k = G.parse_knapsack(text)
    return len(k[1]) if k else 0


def _ddmin(units: List[Any], test: Callable[[List[Any]], bool], allow_empty: bool) -> List[Any]:
    cur = list(units)
    n = 2
    while len(cur) >= 2:
        chunk = max(1, -(-len(cur) // n))
        subsets = [cur[i:i + chunk] for i in range(0, len(cur), chunk)]
        reduced = False
        for s in subsets:
            if len(s) < len(cur) and test(s):
                cur, n, reduced = s, 2, True
                break
        if not reduced:
            for i in range(len(subsets)):
                comp = [x for j, s in enumerate(subsets) if j != i for x in s]
                if len(comp) < len(cur) and test(comp):
                    cur, n, reduced = comp, max(n - 1, 2), True
                    break
        if not reduced:
            if n >= len(cur):
                break
            n = min(len(cur), n * 2)
    if allow_empty and len(cur) == 1 and test([]):
        cur = []
    return cur


def _shrink_int(value: int, target: int, test: Callable[[int], bool], max_steps: int = 24) -> int:
    if value == target:
        return value
    if test(target):
        return target
    good, bad = value, target
    steps = 0
    while abs(good - bad) > 1 and steps < max_steps:
        d = good - bad
        mid = bad + (abs(d) // 2) * (1 if d > 0 else -1)
        if test(mid):
            good = mid
        else:
            bad = mid
        steps += 1
    return good


def minimize(problem_type: str, constraints: Constraints, intended: Dict[str, str], candidate: Dict[str, str],
             failing_input: str, timeout_s: float = 1.0, max_evals: int = 60,
             time_budget_s: float = 45.0) -> Dict[str, Any]:
    c = constraints
    oracle = _Oracle(problem_type, constraints, intended, candidate, timeout_s, max_evals, time_budget_s)
    iout0, cout0 = oracle.baseline(failing_input)

    steps: List[Dict[str, Any]] = []
    best = {"text": failing_input}

    def record(text: str, iout: str, cout: str, note: str) -> None:
        best["text"] = text
        steps.append({"step": len(steps), "size_metric": _size(problem_type, text), "char_len": len(text),
                      "input_text": _clip(text), "intended_out": iout, "candidate_out": cout, "note": note})

    record(failing_input, iout0, cout0, "original failing input")

    def attempt(text: str, note: str) -> bool:
        if len(text) == len(best["text"]) and text == best["text"]:
            return False
        ok, iout, cout = oracle.test(text)
        if ok:
            record(text, iout, cout, note)
            return True
        return False

    lo = c.val_min if c.allow_negative else max(c.val_min, 0)
    target0 = min(max(0, lo), c.val_max)

    try:
        if problem_type == "array":
            arr = G.parse_array(failing_input) or []

            def t_arr(u: List[int]) -> bool:
                return attempt(G.format_array(u), f"ddmin: {len(u)} element(s)")

            arr = _ddmin(arr, t_arr, False)
            for i in range(len(arr)):
                def t_val(v: int, i=i) -> bool:
                    cand = arr[:i] + [v] + arr[i + 1:]
                    return attempt(G.format_array(cand), f"shrink a[{i + 1}] to {v}")
                arr[i] = _shrink_int(arr[i], target0, t_val)

        elif problem_type == "knapsack":
            cap, items = G.parse_knapsack(failing_input) or (0, [])

            def t_items(u: List[Tuple[int, int]]) -> bool:
                return attempt(G.format_knapsack(cap, u), f"ddmin: {len(u)} item(s)")

            items = _ddmin(items, t_items, False)

            def t_cap(v: int) -> bool:
                return attempt(G.format_knapsack(v, items), f"shrink capacity W to {v}")
            cap = _shrink_int(cap, min(max(c.w_min, 0), c.w_max), t_cap)
            for i in range(len(items)):
                for field in (0, 1):
                    def t_f(v: int, i=i, field=field) -> bool:
                        it = list(items)
                        it[i] = (v, it[i][1]) if field == 0 else (it[i][0], v)
                        return attempt(G.format_knapsack(cap, it), f"shrink item {i + 1} {'weight' if field == 0 else 'value'} to {v}")
                    nv = _shrink_int(items[i][field], target0 if target0 >= 1 else max(1, lo), t_f)
                    items[i] = (nv, items[i][1]) if field == 0 else (items[i][0], nv)

        else:
            n, edges = G.parse_graph(failing_input) or (0, [])

            def t_edges(u: List[Tuple[int, int]]) -> bool:
                return attempt(G.format_graph(n, u), f"ddmin: {len(u)} edge(s)")

            edges = _ddmin(edges, t_edges, True)
            # Compact: drop every unused vertex at once, then one by one.
            used = sorted({v for e in edges for v in e})
            if len(used) < n:
                remap = {v: i + 1 for i, v in enumerate(used)}
                new_n = max(len(used), c.n_min)
                if attempt(G.format_graph(new_n, [(remap[u], remap[v]) for u, v in edges]),
                           "compact: re-index used vertices"):
                    n, edges = new_n, [(remap[u], remap[v]) for u, v in edges]
            v = n
            while v >= 1 and n > c.n_min:
                if all(v not in e for e in edges):
                    new_edges = [(u - (u > v), w - (w > v)) for u, w in edges]
                    if attempt(G.format_graph(n - 1, new_edges), f"remove isolated vertex {v}"):
                        n, edges = n - 1, new_edges
                v -= 1
    except _Budget:
        pass

    final = best["text"]
    ok, note = G.validate_input(problem_type, constraints, final)
    orig_chars, min_chars = len(failing_input), len(final)
    reduction = round(max(0.0, 100.0 * (1 - min_chars / orig_chars)), 2) if orig_chars else 0.0
    return {
        "original_input": _clip(failing_input),
        "minimized_input": final,
        "original_chars": orig_chars,
        "minimized_chars": min_chars,
        "reduction_pct": reduction,
        "constraint_valid": ok,
        "constraint_note": note,
        "failure_kind": oracle.kind,
        "evaluations": oracle.evals,
        "steps": steps,
    }
