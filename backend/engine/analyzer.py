"""Static analysis of the intended solution -> assumptions and modelled misconceptions.

Python sources are analysed with the `ast` module; C++ sources with a token/regex
pass over comment-stripped code. The output drives which adversarial generators
are recommended.
"""
from __future__ import annotations

import ast
import re
from typing import Dict, List, Set, Tuple

from .security import _strip_cpp_comments_and_strings


# ------------------------------------------------------------ feature scan
def _cpp_features(code: str) -> Set[str]:
    src = _strip_cpp_comments_and_strings(code)
    f: Set[str] = set()
    if re.search(r"\blong\s+long\b|\bint64_t\b|\bunsigned\s+long\s+long\b|__int128", src):
        f.add("wide_int")
    if re.search(r"\bint\s+(?:best|cur|ans|res|sum|total|mx|max_?sum|answer|result)\b", src):
        f.add("narrow_accumulator")
    if re.search(r"\b(?:best|ans|res|mx|answer|result|maxi|maxsum|max_?sum)\w*\s*=\s*0\s*[;,]", src) or \
       re.search(r"\b(?:int|long\s+long)\s+(?:best|ans|res|mx|answer|result)\w*\s*=\s*0\b", src):
        f.add("zero_init_best")
    if re.search(r"INT_MIN|LLONG_MIN|numeric_limits|-\s*1e18|-\s*INF|LLONG_MAX|INT_MAX", src):
        f.add("sentinel_init")
    loops = _cpp_max_loop_depth(src)
    if loops >= 2:
        f.add("nested_loops")
    if loops >= 3:
        f.add("triple_loops")
    if re.search(r"\bqueue\s*<", src):
        f.add("bfs_queue")
    if re.search(r"\bstack\s*<", src):
        f.add("explicit_stack")
    if re.search(r"\b(?:visited|vis|seen|used)\b", src):
        f.add("visited_array")
    if re.search(r"for\s*\(\s*(?:int|auto)\s+\w+\s*=\s*1\s*;\s*\w+\s*<=\s*\w+", src):
        f.add("one_indexed_loop")
    if re.search(r"\bsort\s*\(", src):
        f.add("sorting")
    if re.search(r"\bdp\b", src):
        f.add("dp_table")
    if re.search(r"\bmemset\s*\(", src):
        f.add("memset")
    if re.search(r"\bmap\s*<\s*int\s*,\s*vector", src) or re.search(r"\bunordered_map\s*<\s*int\s*,\s*vector", src):
        f.add("sparse_adjacency")
    if re.search(r"vector\s*<\s*vector\s*<\s*int\s*>\s*>", src):
        f.add("adjacency_list")
    if _cpp_is_recursive(src):
        f.add("recursion")
    if re.search(r"\b(?:float|double)\b", src):
        f.add("floating_point")
    return f


def _cpp_max_loop_depth(src: str) -> int:
    depth = best = 0
    pending: List[int] = []
    stack: List[bool] = []
    i, n = 0, len(src)
    while i < n:
        m = re.match(r"\b(for|while)\b", src[i:])
        if m and (i == 0 or not (src[i - 1].isalnum() or src[i - 1] == "_")):
            pending.append(1)
            i += len(m.group(1))
            continue
        ch = src[i]
        if ch == "{":
            is_loop = bool(pending)
            if pending:
                pending.pop()
                depth += 1
                best = max(best, depth)
            stack.append(is_loop)
        elif ch == "}":
            if stack and stack.pop():
                depth -= 1
        elif ch == ";" and pending:
            # loop with single-statement body (no braces): counts as depth while it runs
            best = max(best, depth + len(pending))
            pending.pop()
        i += 1
    return best


def _cpp_is_recursive(src: str) -> bool:
    for m in re.finditer(r"\b(?:void|int|long\s+long|bool|auto|double)\s+(\w+)\s*\([^;{)]*\)\s*\{", src):
        name = m.group(1)
        if name == "main":
            continue
        body_start = m.end()
        depth, j = 1, body_start
        while j < len(src) and depth:
            depth += (src[j] == "{") - (src[j] == "}")
            j += 1
        if re.search(r"\b" + re.escape(name) + r"\s*\(", src[body_start:j]):
            return True
    return False


class _PyVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.features: Set[str] = set()
        self.loop_depth = 0
        self.max_depth = 0
        self.func_stack: List[str] = []
        self.recursive = False

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.func_stack.append(node.name)
        self.generic_visit(node)
        self.func_stack.pop()

    def _loop(self, node: ast.AST) -> None:
        self.loop_depth += 1
        self.max_depth = max(self.max_depth, self.loop_depth)
        self.generic_visit(node)
        self.loop_depth -= 1

    visit_For = _loop
    visit_While = _loop

    def visit_ListComp(self, node: ast.ListComp) -> None:
        self.loop_depth += len(node.generators)
        self.max_depth = max(self.max_depth, self.loop_depth)
        self.generic_visit(node)
        self.loop_depth -= len(node.generators)

    def visit_Call(self, node: ast.Call) -> None:
        fn = node.func
        if isinstance(fn, ast.Name):
            if fn.id in self.func_stack:
                self.recursive = True
            if fn.id == "sorted":
                self.features.add("sorting")
            if fn.id == "float":
                self.features.add("floating_point")
        elif isinstance(fn, ast.Attribute):
            if fn.attr == "sort":
                self.features.add("sorting")
            if fn.attr == "setrecursionlimit":
                self.features.add("recursion_limit_raised")
            if fn.attr in ("popleft",):
                self.features.add("bfs_queue")
        if isinstance(fn, ast.Name) and fn.id == "deque":
            self.features.add("bfs_queue")
        self.generic_visit(node)

    def visit_BinOp(self, node: ast.BinOp) -> None:
        if isinstance(node.op, ast.Div):
            self.features.add("true_division")
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        for t in node.targets:
            if isinstance(t, ast.Name):
                nm = t.id.lower()
                if re.match(r"(best|ans|res|mx|answer|result|maxi|maxsum)", nm):
                    if isinstance(node.value, ast.Constant) and node.value.value == 0:
                        self.features.add("zero_init_best")
                    if isinstance(node.value, (ast.UnaryOp, ast.Call)):
                        self.features.add("sentinel_init")
                if nm in ("dp", "memo", "f") or nm.startswith("dp"):
                    self.features.add("dp_table")
                if nm in ("visited", "vis", "seen", "used"):
                    self.features.add("visited_array")
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if node.id in ("dp", "memo"):
            self.features.add("dp_table")
        self.generic_visit(node)


def _py_features(code: str) -> Set[str]:
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return set()
    v = _PyVisitor()
    v.visit(tree)
    f = set(v.features)
    if v.max_depth >= 2:
        f.add("nested_loops")
    if v.max_depth >= 3:
        f.add("triple_loops")
    if v.recursive:
        f.add("recursion")
    f.add("wide_int")  # Python ints are unbounded
    return f


def extract_features(language: str, code: str) -> Set[str]:
    return _cpp_features(code) if language == "cpp" else _py_features(code)


# ---------------------------------------------------------- knowledge base
def _assumptions(problem_type: str, language: str, f: Set[str]) -> Tuple[List[str], List[str]]:
    a: List[str] = []
    ev: List[str] = []
    if problem_type == "array":
        a.append("Answer magnitude can reach N * max|a[i]|; accumulators must be wide enough (64-bit) for the legal range.")
        a.append("The answer subarray must be non-empty, so an all-negative array has a negative answer (not 0).")
        a.append("N may equal the minimum (1) and the maximum; boundary elements a[0] and a[N-1] can be the unique optimum.")
        a.append("The running state must restart correctly after a prefix turns harmful (negative running sum).")
        if "wide_int" in f and language == "cpp":
            a.append("Intended code uses 64-bit integers: the validity of the reference answer depends on values never exceeding 9.2e18.")
        if "sentinel_init" in f:
            a.append("A sentinel minimum (INT_MIN / LLONG_MIN) initialises the best value, which is only correct if every legal value is above it.")
        if "nested_loops" in f:
            a.append("Nested loops detected: correctness is assumed to be paired with a time limit that rules out O(N^2) in the largest tests.")
    elif problem_type == "graph":
        a.append("The graph may be disconnected: the answer must consider every component, not just the one containing vertex 1.")
        a.append("Vertices can be isolated (degree 0), including the case M = 0; they are components of size 1.")
        a.append("Vertices are 1-indexed; arrays sized N instead of N+1 or loops over 0..N-1 will mis-index.")
        a.append("N can be as small as 1 and M as large as the maximum; the adjacency structure must scale to both.")
        if "recursion" in f:
            a.append("Recursion detected: depth can reach N on a path graph, so the recursion limit / stack size is an assumption.")
        if "bfs_queue" in f or "explicit_stack" in f:
            a.append("Traversal is iterative (queue/stack), so deep chains are assumed safe from stack overflow.")
        if "visited_array" in f:
            a.append("A visited marker is reset exactly once per run; reuse across components must not double count vertices.")
    else:
        a.append("Each item can be used at most once (0/1), so the DP capacity loop must iterate downward (or use a copy).")
        a.append("Optimal substructure does not hold for greedy orderings; value-sorted or ratio-sorted greedy is not safe.")
        a.append("An item with weight exactly equal to the remaining capacity must be selectable (<=, not <).")
        a.append("The empty selection is legal: when nothing fits the answer is 0.")
        if "dp_table" in f:
            a.append("A DP table of size W+1 is assumed to cover capacity W inclusive; any smaller array breaks the boundary.")
        if "sorting" in f:
            a.append("The code sorts items, which implicitly assumes a greedy exchange argument holds for this problem.")
        if "true_division" in f or "floating_point" in f:
            a.append("Floating-point division is used (ratio comparison), which can mis-order ties and large values.")
    if "recursion" in f and problem_type != "graph":
        a.append("Recursion detected: maximum recursion depth is an unvalidated assumption for large N.")
    if "nested_loops" in f and problem_type != "array":
        a.append("Nested loops detected: running time is assumed to fit the limit at maximum N (and W).")
    return a, ev


def _catalog(problem_type: str, f: Set[str]) -> List[Dict[str, object]]:
    def mk(name, category, flaw, strategies, likelihood, evidence):
        return {"name": name, "category": category, "flaw": flaw,
                "recommended_strategies": strategies, "likelihood": likelihood, "evidence": evidence}

    if problem_type == "array":
        return [
            mk("32-bit integer overflow", "integer-overflow",
               "Accumulating a sum of up to N values of size 1e9 in a 32-bit int wraps around once the total exceeds 2^31-1.",
               ["overflow_32bit", "boundary_max", "alternating_extremes"], "high",
               ["64-bit accumulator in the reference suggests overflow is the key trap"] if "wide_int" in f else
               ["no wide integer type found: reference itself may overflow"]),
            mk("Zero-initialised maximum", "initialization",
               "Starting the best value at 0 reports 0 for all-negative inputs, where the true answer is the largest negative element.",
               ["all_negative", "boundary_min"], "high" if "sentinel_init" in f else "medium",
               ["reference uses a sentinel initial value"] if "sentinel_init" in f else []),
            mk("Quadratic brute force", "complexity",
               "Enumerating all (i, j) pairs is correct but O(N^2); it passes small tests and times out at N near the maximum.",
               ["large_quadratic_trap", "boundary_max"], "high",
               ["reference is linear (single loop)"] if "nested_loops" not in f else ["reference itself has nested loops"]),
            mk("Off-by-one at array ends", "boundary",
               "Loops that start at index 1 or stop at n-2 never consider a[0] or a[N-1] as the optimum.",
               ["off_by_one_edge", "off_by_one_edge_last", "boundary_min"], "medium", []),
            mk("Distinctness / tie assumption", "assumption",
               "Assuming a strict improvement exists or that values are distinct breaks when all values are equal.",
               ["all_equal", "alternating_extremes"], "low", []),
        ]
    if problem_type == "graph":
        return [
            mk("Assumes the graph is connected", "assumption",
               "Running a single traversal from vertex 1 only measures vertex 1's component.",
               ["disconnected_components", "isolated_vertices"], "high",
               ["single-source traversal pattern"] if "bfs_queue" in f or "recursion" in f else []),
            mk("Ignores isolated vertices", "boundary",
               "Iterating only over vertices that appear in edges (or answering 0 when M = 0) drops size-1 components.",
               ["isolated_vertices", "minimal_single_node"], "high",
               ["sparse adjacency keyed by edge endpoints"] if "sparse_adjacency" in f else []),
            mk("Indexing error (0 vs 1-indexed)", "implementation",
               "Treating vertices as 0-indexed or sizing arrays N instead of N+1 corrupts memory or drops vertex N.",
               ["star_graph", "minimal_single_node", "dense_edge_boundary"], "medium",
               ["1-indexed loop found"] if "one_indexed_loop" in f else []),
            mk("Recursion depth overflow", "complexity",
               "A recursive DFS on a path of N vertices overflows the stack or Python recursion limit.",
               ["bamboo_path"], "high" if "recursion" in f else "low",
               ["recursive function detected"] if "recursion" in f else ["reference is iterative"]),
            mk("Edge-count capacity", "boundary",
               "Fixed-size edge buffers or O(N*M) neighbour scans fail or time out at maximum M.",
               ["dense_edge_boundary", "star_graph"], "medium", []),
        ]
    return [
        mk("Greedy by highest value", "greedy-fallacy",
           "Taking the most valuable item first can waste capacity that two medium items would use better.",
           ["anti_greedy_value", "boundary_single_item"], "high",
           ["sorting present in reference"] if "sorting" in f else []),
        mk("Greedy by value/weight ratio", "greedy-fallacy",
           "The best-ratio item can block a better combination; ratio greedy is optimal only for the fractional problem.",
           ["anti_greedy_ratio", "equal_weight_tiebreaker"], "high", []),
        mk("Unbounded reuse (forward capacity loop)", "implementation",
           "Iterating capacity upward in a 1D DP lets one item be counted many times.",
           ["item_reuse_trap"], "medium", ["1D dp table found"] if "dp_table" in f else []),
        mk("Capacity boundary off-by-one", "boundary",
           "dp sized W instead of W+1, or '<' instead of '<=' when testing whether an item fits.",
           ["boundary_single_item", "max_weight_boundary"], "medium", []),
        mk("Empty selection / nothing fits", "boundary",
           "Not allowing the empty set (init to -inf, or forcing the first item) fails when every item is too heavy.",
           ["zero_capacity_or_too_heavy"], "medium", []),
    ]


def analyze(language: str, code: str, problem_type: str) -> Dict[str, object]:
    f = extract_features(language, code)
    assumptions, _ = _assumptions(problem_type, language, f)
    catalog = _catalog(problem_type, f)
    order = {"high": 0, "medium": 1, "low": 2}
    catalog.sort(key=lambda m: order.get(str(m["likelihood"]), 3))
    strategies: List[str] = []
    for m in catalog:
        for s in m["recommended_strategies"]:  # type: ignore[union-attr]
            if s not in strategies:
                strategies.append(s)
    return {
        "assumptions": assumptions,
        "modeled_misconceptions": catalog,
        "recommended_strategies": strategies,
        "features": sorted(f),
    }


def match_misconception(problem_type: str, text: str) -> Dict[str, object]:
    """Best-effort mapping from a candidate's free-text misconception to the catalog."""
    words = set(re.findall(r"[a-z0-9]+", text.lower()))
    best, best_score = None, 0
    for m in _catalog(problem_type, set()):
        mw = set(re.findall(r"[a-z0-9]+", (str(m["name"]) + " " + str(m["flaw"])).lower()))
        score = len(words & mw)
        if score > best_score:
            best, best_score = m, score
    return best or {}
