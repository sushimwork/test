"""Targeted adversarial generators and the strict constraint validator.

Every generator is deterministic. Every generated test is stamped with
constraint_valid / constraint_note by validate_input(), which is the single
source of truth for "is this input legal under the stated constraints".
"""
from __future__ import annotations

import random
import re
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from .models import Constraints

INT_RE = re.compile(r"^[+-]?\d+$")
INT32_MAX = 2**31 - 1

ARRAY_GENERATORS = [
    "boundary_min", "boundary_max", "all_equal", "all_negative",
    "alternating_extremes", "overflow_32bit", "off_by_one_edge",
    "off_by_one_edge_last", "large_quadratic_trap",
]
GRAPH_GENERATORS = [
    "isolated_vertices", "disconnected_components", "bamboo_path", "star_graph",
    "minimal_single_node", "dense_edge_boundary",
]
KNAPSACK_GENERATORS = [
    "boundary_single_item", "item_reuse_trap", "zero_capacity_or_too_heavy",
    "anti_greedy_value", "anti_greedy_ratio", "equal_weight_tiebreaker",
    "max_weight_boundary",
]
GENERATOR_NAMES = {
    "array": ARRAY_GENERATORS,
    "graph": GRAPH_GENERATORS,
    "knapsack": KNAPSACK_GENERATORS,
}


# ------------------------------------------------------------------ parsing
def _to_int(tok: str) -> Optional[int]:
    return int(tok) if INT_RE.match(tok) else None


def parse_array(text: str) -> Optional[List[int]]:
    toks = text.split()
    if not toks:
        return None
    n = _to_int(toks[0])
    if n is None or n < 0 or len(toks) - 1 != n:
        return None
    vals = [_to_int(t) for t in toks[1:]]
    if any(v is None for v in vals):
        return None
    return [int(v) for v in vals]


def parse_graph(text: str) -> Optional[Tuple[int, List[Tuple[int, int]]]]:
    toks = text.split()
    if len(toks) < 2:
        return None
    n, m = _to_int(toks[0]), _to_int(toks[1])
    if n is None or m is None or n < 0 or m < 0 or len(toks) != 2 + 2 * m:
        return None
    vals = [_to_int(t) for t in toks[2:]]
    if any(v is None for v in vals):
        return None
    edges = [(int(vals[2 * i]), int(vals[2 * i + 1])) for i in range(m)]
    return n, edges


def parse_knapsack(text: str) -> Optional[Tuple[int, List[Tuple[int, int]]]]:
    toks = text.split()
    if len(toks) < 2:
        return None
    n, cap = _to_int(toks[0]), _to_int(toks[1])
    if n is None or cap is None or n < 0 or len(toks) != 2 + 2 * n:
        return None
    vals = [_to_int(t) for t in toks[2:]]
    if any(v is None for v in vals):
        return None
    items = [(int(vals[2 * i]), int(vals[2 * i + 1])) for i in range(n)]
    return cap, items


def format_array(a: Sequence[int]) -> str:
    return f"{len(a)}\n{' '.join(str(x) for x in a)}\n"


def format_graph(n: int, edges: Sequence[Tuple[int, int]]) -> str:
    lines = [f"{n} {len(edges)}"] + [f"{u} {v}" for u, v in edges]
    return "\n".join(lines) + "\n"


def format_knapsack(cap: int, items: Sequence[Tuple[int, int]]) -> str:
    lines = [f"{len(items)} {cap}"] + [f"{w} {v}" for w, v in items]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- validator
class _DSU:
    def __init__(self, n: int) -> None:
        self.p = list(range(n + 1))

    def find(self, x: int) -> int:
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[ra] = rb


def validate_input(problem_type: str, constraints: Constraints, input_str: str) -> Tuple[bool, str]:
    """Parse every token and verify the input against the constraints."""
    c = constraints
    if not isinstance(input_str, str) or not input_str.strip():
        return False, "Empty input"
    toks = input_str.split()
    lo = c.val_min if c.allow_negative else max(c.val_min, 0)
    hi = c.val_max
    if problem_type == "array":
        n = _to_int(toks[0])
        if n is None:
            return False, f"N is not an integer: '{toks[0][:20]}'"
        if not (c.n_min <= n <= c.n_max):
            return False, f"N={n} outside [{c.n_min}, {c.n_max}]"
        if len(toks) - 1 != n:
            return False, f"Expected {n} values, found {len(toks) - 1}"
        seen = set()
        for i, t in enumerate(toks[1:], start=1):
            v = _to_int(t)
            if v is None:
                return False, f"a[{i}] is not an integer: '{t[:20]}'"
            if v < lo or v > hi:
                if v < 0 and not c.allow_negative:
                    return False, f"a[{i}]={v} is negative but allow_negative=False"
                return False, f"a[{i}]={v} outside [{lo}, {hi}]"
            if not c.allow_duplicates:
                if v in seen:
                    return False, f"duplicate value {v} but allow_duplicates=False"
                seen.add(v)
        return True, f"OK: N={n}, all {n} values in [{lo}, {hi}]"

    if problem_type == "graph":
        if len(toks) < 2:
            return False, "Missing 'N M' header"
        n, m = _to_int(toks[0]), _to_int(toks[1])
        if n is None or m is None:
            return False, "N or M is not an integer"
        if not (c.n_min <= n <= c.n_max):
            return False, f"N={n} outside [{c.n_min}, {c.n_max}]"
        if not (0 <= m <= c.m_max):
            return False, f"M={m} outside [0, {c.m_max}]"
        if len(toks) != 2 + 2 * m:
            return False, f"Expected {2 * m} edge tokens, found {len(toks) - 2}"
        dsu = _DSU(n)
        seen_e = set()
        for i in range(m):
            u, v = _to_int(toks[2 + 2 * i]), _to_int(toks[3 + 2 * i])
            if u is None or v is None:
                return False, f"edge {i + 1} has a non-integer endpoint"
            if not (1 <= u <= n and 1 <= v <= n):
                return False, f"edge {i + 1} ({u},{v}) has an endpoint outside [1, {n}]"
            if u == v:
                return False, f"edge {i + 1} is a self-loop ({u},{v})"
            key = (min(u, v), max(u, v))
            if not c.allow_duplicates and key in seen_e:
                return False, f"parallel edge {key} but allow_duplicates=False"
            seen_e.add(key)
            dsu.union(u, v)
        if c.connected_only:
            roots = {dsu.find(x) for x in range(1, n + 1)}
            if len(roots) != 1:
                return False, f"graph has {len(roots)} components but connected_only=True"
        return True, f"OK: N={n}, M={m}, 1-indexed endpoints, no self-loops"

    if problem_type == "knapsack":
        if len(toks) < 2:
            return False, "Missing 'N W' header"
        n, cap = _to_int(toks[0]), _to_int(toks[1])
        if n is None or cap is None:
            return False, "N or W is not an integer"
        if not (c.n_min <= n <= c.n_max):
            return False, f"N={n} outside [{c.n_min}, {c.n_max}]"
        if not (c.w_min <= cap <= c.w_max):
            return False, f"W={cap} outside [{c.w_min}, {c.w_max}]"
        if len(toks) != 2 + 2 * n:
            return False, f"Expected {2 * n} item tokens, found {len(toks) - 2}"
        seen_i = set()
        for i in range(n):
            w, v = _to_int(toks[2 + 2 * i]), _to_int(toks[3 + 2 * i])
            if w is None or v is None:
                return False, f"item {i + 1} has a non-integer field"
            if w < lo or w > hi:
                return False, f"item {i + 1} weight {w} outside [{lo}, {hi}]"
            if v < lo or v > hi:
                return False, f"item {i + 1} value {v} outside [{lo}, {hi}]"
            if not c.allow_duplicates:
                if (w, v) in seen_i:
                    return False, f"duplicate item ({w},{v}) but allow_duplicates=False"
                seen_i.add((w, v))
        return True, f"OK: N={n}, W={cap}, all weights/values in [{lo}, {hi}]"

    return False, f"Unknown problem_type '{problem_type}'"


# ----------------------------------------------------------------- helpers
def _rng(name: str) -> random.Random:
    return random.Random(f"adversaryforge::{name}")


def _small(c: Constraints, cap: int = 8) -> int:
    return max(c.n_min, min(c.n_max, cap))


def _mk(name: str, text: str, mis: str, why: str) -> Dict[str, object]:
    return {"name": name, "input": text, "targeted_misconception": mis, "explanation": why}


# ------------------------------------------------------------------- array
def _array_tests(c: Constraints) -> List[Dict[str, object]]:
    out: List[Dict[str, object]] = []
    big = c.val_max
    small_n = _small(c)

    # boundary_min
    n = c.n_min
    vals = [c.val_min if i % 2 == 0 else c.val_max for i in range(n)]
    out.append(_mk(
        "boundary_min", format_array(vals),
        "Fails on the smallest legal input size",
        f"N={n} (the minimum). Solutions that assume at least two elements, or that read/write a[1] "
        f"unconditionally, break here. Values sit on the value bounds [{c.val_min}, {c.val_max}]."))

    # boundary_max
    n = c.n_max
    r = _rng("boundary_max")
    vals = [r.choice([c.val_min, c.val_max, 0 if c.val_min <= 0 <= c.val_max else c.val_max]) for _ in range(n)]
    out.append(_mk(
        "boundary_max", format_array(vals),
        "Fails or times out at the maximum legal input size",
        f"N={n} (the maximum) with extreme values. Exposes quadratic work, fixed-size buffers and "
        f"slow I/O at the top of the constraint range."))

    # all_equal
    n = small_n
    v = big
    out.append(_mk(
        "all_equal", format_array([v] * n),
        "Assumes elements are distinct or that a strict improvement always exists",
        f"Every element equals {v}. Tie-breaking logic, strict '<' vs '<=' comparisons and "
        f"solutions that rely on distinct values behave differently here."))

    # all_negative
    r = _rng("all_negative")
    n = small_n
    neg_lo = c.val_min if c.val_min < 0 else -10
    vals = [r.randint(max(neg_lo, -10**9), -1) if neg_lo <= -1 else -1 for _ in range(n)]
    vals[0] = -1
    if c.val_min < -1:
        vals[-1] = max(c.val_min, -3)
    out.append(_mk(
        "all_negative", format_array(vals),
        "Zero-initialised maximum / assumes the answer is non-negative",
        "Every element is negative, so the best non-empty subarray is the single largest (least negative) "
        "element. Solutions that start best=0 or reset to 0 report 0, which is not a legal non-empty answer."))

    # alternating_extremes
    n = _small(c, 9)
    vals = [c.val_max if i % 2 == 0 else c.val_min for i in range(n)]
    out.append(_mk(
        "alternating_extremes", format_array(vals),
        "Mishandles sign changes and extreme swings",
        f"Values alternate between {c.val_max} and {c.val_min}. Running sums reset and spike; "
        f"solutions that do not restart correctly or that overflow intermediate sums fail."))

    # overflow_32bit
    need = INT32_MAX // max(1, c.val_max) + 2 if c.val_max > 0 else 3
    n = min(c.n_max, max(c.n_min, need))
    out.append(_mk(
        "overflow_32bit", format_array([c.val_max] * n),
        "32-bit integer overflow in the accumulated sum",
        f"{n} copies of {c.val_max}: the true answer is {n * c.val_max}, which exceeds 2^31-1 = {INT32_MAX}. "
        f"A solution that accumulates in 32-bit int wraps around and prints a wrong value."))

    # off_by_one_edge (answer at index 0)
    n = _small(c, 7)
    filler = -1 if (c.allow_negative and c.val_min <= -1) else c.val_min
    vals = [c.val_max] + [filler] * (n - 1)
    out.append(_mk(
        "off_by_one_edge", format_array(vals),
        "Off-by-one: first element ignored (loop starts at index 1)",
        f"The unique optimal subarray is just a[0]={c.val_max}; everything after it is {filler}. "
        f"Loops that start at i=1 or drop the first element miss the answer."))

    # off_by_one_edge_last
    vals = [filler] * (n - 1) + [c.val_max]
    out.append(_mk(
        "off_by_one_edge_last", format_array(vals),
        "Off-by-one: last element ignored (loop stops at n-2)",
        f"The unique optimal subarray is just a[N-1]={c.val_max}. Loops that stop at i<n-1 or "
        f"flush the running best before the final element miss it."))

    # large_quadratic_trap
    n = c.n_max
    r = _rng("large_quadratic_trap")
    lo = c.val_min if c.allow_negative else max(0, c.val_min)
    span_lo = max(lo, -(c.val_max // 4)) if c.allow_negative else lo
    vals = [r.randint(span_lo, c.val_max) for _ in range(n)]
    out.append(_mk(
        "large_quadratic_trap", format_array(vals),
        "Quadratic O(N^2) algorithm where O(N) is required",
        f"N={n} random values. An O(N) scan finishes in a few milliseconds while a nested-loop "
        f"O(N^2) solution performs ~{n * (n + 1) // 2:,} steps and exceeds the time limit."))
    return out


# ------------------------------------------------------------------- graph
def _unique_edges(r: random.Random, n: int, m: int) -> List[Tuple[int, int]]:
    maxm = n * (n - 1) // 2
    m = min(m, maxm)
    seen = set()
    edges: List[Tuple[int, int]] = []
    while len(edges) < m:
        u, v = r.randint(1, n), r.randint(1, n)
        if u == v:
            continue
        key = (min(u, v), max(u, v))
        if key in seen:
            continue
        seen.add(key)
        edges.append((u, v))
    return edges


def _graph_tests(c: Constraints) -> List[Dict[str, object]]:
    out: List[Dict[str, object]] = []

    n = _small(c, 6)
    out.append(_mk(
        "isolated_vertices", format_graph(n, []),
        "Ignores isolated vertices / assumes M>0 (answer 0 when there are no edges)",
        f"N={n}, M=0: every vertex is its own component, so the largest component has size 1. "
        f"Solutions that only iterate over vertices appearing in edges output 0."))

    n = max(c.n_min, 8) if c.n_max >= 8 else c.n_max
    if n >= 8 and c.m_max >= 4:
        edges = [(1, 2), (3, 4), (4, 5), (5, 6)]
        # node 7, 8 isolated; largest component {3,4,5,6} does not contain node 1
        note_n = n
        text = format_graph(note_n, edges)
    else:
        edges = []
        text = format_graph(max(c.n_min, 1), [])
    out.append(_mk(
        "disconnected_components", text,
        "Assumes the graph is connected / only explores from node 1",
        "Two or more components: {1,2} is small while the largest component {3,4,5,6} does not contain "
        "vertex 1, plus isolated vertices. A single BFS/DFS from node 1 reports the wrong size."))

    n = min(c.n_max, c.m_max + 1) if c.m_max >= 1 else c.n_min
    n = max(n, c.n_min)
    edges = [(i, i + 1) for i in range(1, n)]
    out.append(_mk(
        "bamboo_path", format_graph(n, edges),
        "Recursion depth / stack overflow on deep linear chains",
        f"A single path 1-2-...-{n} (depth {n}). Recursive DFS may exhaust the stack and level-by-level "
        f"algorithms are maximally deep; the whole graph is one component of size {n}."))

    n = min(c.n_max, c.m_max + 1, 1000) if c.m_max >= 1 else c.n_min
    n = max(n, c.n_min)
    center = n
    edges = [(center, i) for i in range(1, n)]
    out.append(_mk(
        "star_graph", format_graph(n, edges),
        "Degree-skew: one hub with very high degree and 1-indexing at the hub",
        f"Hub vertex {center} adjacent to all others. Stresses adjacency handling, high-degree vertices "
        f"and code that special-cases vertex 1 or the first vertex."))

    n = c.n_min
    out.append(_mk(
        "minimal_single_node", format_graph(n, []),
        "Fails on the minimal graph (single vertex, no edges)",
        f"N={n}, M=0. The correct answer is 1. Solutions that initialise the answer to 0 and only update "
        f"inside edge loops, or that index adjacency[1] before allocating it, fail."))

    r = _rng("dense_edge_boundary")
    m = c.m_max
    n = c.n_min
    if c.allow_duplicates:
        n = max(c.n_min, min(c.n_max, 50))
    else:
        while n * (n - 1) // 2 < m and n < c.n_max:
            n += 1
    if m > 0 and n >= 2:
        if c.allow_duplicates:
            edges = []
            while len(edges) < m:
                u, v = r.randint(1, n), r.randint(1, n)
                if u != v:
                    edges.append((u, v))
        else:
            edges = _unique_edges(r, n, m)
    else:
        edges = []
    out.append(_mk(
        "dense_edge_boundary", format_graph(n, edges),
        "Fails at the maximum edge count M (dense graph, fixed-size buffers, O(M*N) work)",
        f"N={n}, M={len(edges)} (the maximum allowed). Exposes undersized edge arrays and "
        f"super-linear traversal of the adjacency structure."))
    return out


# ---------------------------------------------------------------- knapsack
def _knapsack_tests(c: Constraints) -> List[Dict[str, object]]:
    out: List[Dict[str, object]] = []
    vmax = c.val_max
    vmin = max(c.val_min, 0)

    # boundary_single_item: single item that exactly fills the knapsack
    cap = min(c.w_max, vmax)
    out.append(_mk(
        "boundary_single_item", format_knapsack(cap, [(cap, vmax)]),
        "Fails on N=1 and when an item exactly fills the capacity (<= vs < boundary)",
        f"One item with weight == W == {cap}. Solutions using 'weight < W' instead of 'weight <= W' "
        f"reject the only item and print 0 instead of {vmax}."))

    # item_reuse_trap
    out.append(_mk(
        "item_reuse_trap", format_knapsack(10, [(5, 7)]),
        "Unbounded reuse: 1D DP capacity loop runs upward instead of downward",
        "One item (w=5, v=7) with W=10. 0/1 knapsack answer is 7; a forward capacity loop reuses the item "
        "twice and prints 14."))

    # zero_capacity_or_too_heavy
    cap = c.w_min
    items = [(cap + 1, vmax), (cap + 2, max(vmax - 1, 1)), (cap + 3, max(vmax - 2, 1))]
    items = [(w, v) for w, v in items]
    out.append(_mk(
        "zero_capacity_or_too_heavy", format_knapsack(cap, items),
        "No item fits: mishandles empty selection / minimum capacity",
        f"W={cap} (the minimum) and every item is heavier than W. The only feasible choice is to take "
        f"nothing, so the answer is 0. Solutions that always take the first item or init to -inf fail."))

    # anti_greedy_value
    out.append(_mk(
        "anti_greedy_value", format_knapsack(10, [(10, 11), (5, 10), (5, 10)]),
        "Greedy by highest value is optimal",
        "One heavy high-value item (w=10, v=11) is beaten by two medium items (w=5, v=10 each, total 20). "
        "Sorting by value descending grabs the heavy item first and returns 11 instead of 20."))

    # anti_greedy_ratio
    out.append(_mk(
        "anti_greedy_ratio", format_knapsack(10, [(2, 5), (5, 10), (5, 10)]),
        "Greedy by value/weight ratio is optimal",
        "The best-ratio item (w=2, v=5, ratio 2.5) blocks the optimal pair of (w=5, v=10) items: "
        "ratio-greedy takes 5+10=15 and cannot fit the second medium item, while the optimum is 20."))

    # equal_weight_tiebreaker
    items = [(4, 5), (4, 9), (4, 3), (4, 9), (4, 7)]
    out.append(_mk(
        "equal_weight_tiebreaker", format_knapsack(10, items),
        "Tie handling when many items share the same weight",
        "All items weigh 4 and W=10 fits exactly two. The answer is the two largest values (9+9=18). "
        "Unstable tie-breaking or per-weight dictionaries that keep one item per weight get this wrong."))

    # max_weight_boundary
    r = _rng("max_weight_boundary")
    n = _small(c, 100)
    cap = c.w_max
    items = [(r.randint(max(vmin, 1), max(vmin, 1, min(vmax, cap))), r.randint(max(vmin, 1), max(vmin, 1, vmax)))
             for _ in range(n)]
    items[0] = (min(vmax, cap), vmax)
    out.append(_mk(
        "max_weight_boundary", format_knapsack(cap, items),
        "Capacity array too small / off-by-one at W = maximum",
        f"N={n}, W={cap} (maximum) with items up to weight {vmax}. An array dp[W] instead of dp[W+1], or a "
        f"loop that stops at W-1, misses states at the capacity boundary."))
    return out


_DISPATCH: Dict[str, Callable[[Constraints], List[Dict[str, object]]]] = {
    "array": _array_tests,
    "graph": _graph_tests,
    "knapsack": _knapsack_tests,
}


def generate_tests(problem_type: str, constraints: Constraints) -> List[Dict[str, object]]:
    """Generate the targeted adversarial suite and stamp each test with validator results."""
    if problem_type not in _DISPATCH:
        raise ValueError(f"Unknown problem_type '{problem_type}'")
    tests = _DISPATCH[problem_type](constraints)
    for i, t in enumerate(tests, start=1):
        t["id"] = f"t{i:02d}"
        ok, note = validate_input(problem_type, constraints, str(t["input"]))
        t["constraint_valid"] = ok
        t["constraint_note"] = note
        t["chars"] = len(str(t["input"]))
        t["n"] = _size_of(problem_type, str(t["input"]))
    return tests


def _size_of(problem_type: str, text: str) -> int:
    toks = text.split()
    try:
        return int(toks[0])
    except (IndexError, ValueError):
        return 0


# ------------------------------------------------------------------ stress
def generate_stress(problem_type: str, constraints: Constraints, tiers: int = 5) -> List[Tuple[int, str]]:
    """Five progressively larger, constraint-compliant datasets up to stress_max_n."""
    c = constraints
    top = min(c.stress_max_n or c.n_max, c.n_max)
    top = max(top, c.n_min)
    fracs = [1 / 16, 1 / 8, 1 / 4, 1 / 2, 1.0][-tiers:]
    sizes: List[int] = []
    for f in fracs:
        s = max(c.n_min, int(round(top * f)))
        if not sizes or s > sizes[-1]:
            sizes.append(s)
    out: List[Tuple[int, str]] = []
    for s in sizes:
        r = _rng(f"stress::{problem_type}::{s}")
        if problem_type == "array":
            lo = c.val_min if c.allow_negative else max(c.val_min, 0)
            if c.allow_duplicates:
                vals = [r.randint(lo, c.val_max) for _ in range(s)]
            else:
                vals = r.sample(range(lo, c.val_max + 1), s) if (c.val_max - lo + 1) >= s else [r.randint(lo, c.val_max) for _ in range(s)]
            out.append((s, format_array(vals)))
        elif problem_type == "graph":
            m = min(c.m_max, 2 * s)
            edges: List[Tuple[int, int]] = []
            seen = set()
            if c.connected_only and s > 1:
                for v in range(2, s + 1):
                    u = r.randint(1, v - 1)
                    edges.append((u, v))
                    seen.add((u, v))
                m = max(m, len(edges))
            while len(edges) < m and s >= 2 and len(seen) < s * (s - 1) // 2:
                u, v = r.randint(1, s), r.randint(1, s)
                if u == v:
                    continue
                key = (min(u, v), max(u, v))
                if key in seen:
                    continue
                seen.add(key)
                edges.append((u, v))
            out.append((s, format_graph(s, edges)))
        else:
            lo = max(c.val_min, 1)
            items = [(r.randint(lo, max(lo, min(c.val_max, c.w_max))), r.randint(lo, max(lo, c.val_max))) for _ in range(s)]
            out.append((s, format_knapsack(c.w_max, items)))
    return out
