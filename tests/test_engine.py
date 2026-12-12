"""AdversaryForge test suite: real g++ / Python execution, no mocks."""
import io
import os
import sys
import zipfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.engine import analyzer, generators, minimizer, presets, runner  # noqa: E402
from backend.engine.models import Constraints  # noqa: E402
from backend.engine.security import check_code  # noqa: E402

PRESETS = {p["id"]: p for p in presets.get_presets()}


# ------------------------------------------------------- independent references
def ref_kadane(a):
    best = cur = a[0]
    for x in a[1:]:
        cur = max(x, cur + x)
        best = max(best, cur)
    return best


def ref_components(n, edges):
    parent = list(range(n + 1))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for u, v in edges:
        parent[find(u)] = find(v)
    sizes = {}
    for v in range(1, n + 1):
        sizes[find(v)] = sizes.get(find(v), 0) + 1
    return max(sizes.values())


def ref_knapsack(cap, items):
    dp = [0] * (cap + 1)
    for w, v in items:
        for c in range(cap, w - 1, -1):
            dp[c] = max(dp[c], dp[c - w] + v)
    return dp[cap]


def reference_answer(ptype, text):
    if ptype == "array":
        return ref_kadane(generators.parse_array(text))
    if ptype == "graph":
        n, e = generators.parse_graph(text)
        return ref_components(n, e)
    cap, items = generators.parse_knapsack(text)
    return ref_knapsack(cap, items)


def suite(pid):
    p = PRESETS[pid]
    return p, runner.run_suite(p["problem_type"], Constraints(**p["constraints"]),
                               {"language": p["language"], "code": p["intended_code"]}, p["candidates"], p["timeout_s"])


@pytest.fixture(scope="module")
def runs():
    return {pid: suite(pid) for pid in PRESETS}


# ------------------------------------------------------------------- security
def test_security_cpp_blocks():
    assert check_code("cpp", "#include <bits/stdc++.h>\nint main(){return 0;}")[0]
    assert not check_code("cpp", "#include <fstream>\nint main(){}")[0]
    assert not check_code("cpp", "#include <unistd.h>\nint main(){}")[0]
    assert not check_code("cpp", '#include "../secret.h"\nint main(){}')[0]
    assert not check_code("cpp", "#include <sys/socket.h>\nint main(){}")[0]
    assert not check_code("cpp", "#include <thread>\nint main(){}")[0]
    assert not check_code("cpp", "#include <iostream>\nint main(){ system (\"ls\"); }")[0]
    assert not check_code("cpp", "#include <iostream>\nint main(){ fork(); }")[0]
    assert not check_code("cpp", "#include <iostream>\nint main(){ __asm__(\"nop\"); }")[0]
    assert not check_code("cpp", "#include <iostream>\nint main(){ freopen(\"a\",\"r\",stdin); }")[0]
    # a mention inside a comment or string is harmless
    assert check_code("cpp", '#include <iostream>\nint main(){ /* system( */ std::cout << "fork(";}')[0]


def test_security_python_blocks():
    assert check_code("python", "import sys\nprint(sys.stdin.read())")[0]
    assert check_code("python", "x = input()\nprint(x)")[0]
    assert not check_code("python", "import os\n")[0]
    assert not check_code("python", "import subprocess\n")[0]
    assert not check_code("python", "open('x')\n")[0]
    assert not check_code("python", "eval('1')\n")[0]
    assert not check_code("python", "__import__('os')\n")[0]
    assert not check_code("python", "getattr(1, 'x')\n")[0]
    assert not check_code("python", "import sys\nsys.exit(0)\n")[0]
    ok, msg = check_code("python", "def (:\n")
    assert not ok and "SyntaxError" in msg
    assert not check_code("python", "x = 1\n" * 20000)[0]  # > 32 KB


# ------------------------------------------------------------------ validator
def test_validator_array():
    c = Constraints(n_min=1, n_max=5, val_min=-10, val_max=10, allow_negative=True, allow_duplicates=True)
    assert generators.validate_input("array", c, "3\n1 2 3\n")[0]
    assert not generators.validate_input("array", c, "3\n1 2\n")[0]            # count mismatch
    assert not generators.validate_input("array", c, "2\n1 11\n")[0]           # out of range
    assert not generators.validate_input("array", c, "6\n1 2 3 4 5 6\n")[0]    # N too large
    assert not generators.validate_input("array", c, "2\n1 x\n")[0]            # non-integer
    cn = Constraints(n_min=1, n_max=5, val_min=-10, val_max=10, allow_negative=False)
    assert not generators.validate_input("array", cn, "1\n-1\n")[0]
    cd = Constraints(n_min=1, n_max=5, val_min=-10, val_max=10, allow_duplicates=False)
    assert not generators.validate_input("array", cd, "2\n4 4\n")[0]
    assert generators.validate_input("array", cd, "2\n4 5\n")[0]


def test_validator_graph():
    c = Constraints(n_min=1, n_max=6, m_max=5, allow_duplicates=False, connected_only=False)
    assert generators.validate_input("graph", c, "3 2\n1 2\n2 3\n")[0]
    assert not generators.validate_input("graph", c, "3 1\n1 4\n")[0]          # endpoint out of range
    assert not generators.validate_input("graph", c, "3 1\n2 2\n")[0]          # self loop
    assert not generators.validate_input("graph", c, "3 2\n1 2\n2 1\n")[0]     # parallel edge
    assert not generators.validate_input("graph", c, "3 1\n1 2\n1 3\n")[0]     # token count
    assert not generators.validate_input("graph", c, "3 6\n" + "1 2\n" * 6)[0]  # M too large
    cc = Constraints(n_min=1, n_max=6, m_max=5, connected_only=True)
    assert generators.validate_input("graph", cc, "3 2\n1 2\n2 3\n")[0]
    assert not generators.validate_input("graph", cc, "3 1\n1 2\n")[0]         # node 3 isolated (Union-Find)


def test_validator_knapsack():
    c = Constraints(n_min=1, n_max=3, val_min=1, val_max=50, w_min=1, w_max=20, allow_negative=False)
    assert generators.validate_input("knapsack", c, "2 10\n3 4\n5 6\n")[0]
    assert not generators.validate_input("knapsack", c, "2 21\n3 4\n5 6\n")[0]   # capacity
    assert not generators.validate_input("knapsack", c, "2 10\n0 4\n5 6\n")[0]   # weight below min
    assert not generators.validate_input("knapsack", c, "2 10\n3 4\n")[0]        # token count


def test_invalid_tests_are_flagged_not_executed():
    p = PRESETS[1]
    cons = Constraints(**{**p["constraints"], "allow_negative": False, "val_min": 0})
    res = runner.run_suite("array", cons, {"language": "cpp", "code": p["intended_code"]}, p["candidates"][:1], 1.0)
    by_name = {t["name"]: t for t in res["tests"]}
    assert not by_name["all_negative"]["constraint_valid"]
    assert res["matrix"][by_name["all_negative"]["id"]]["c1"]["verdict"] == "N/A"
    assert res["report"]["valid_tests"] < res["report"]["total_tests"]


# --------------------------------------------------------------- generators
@pytest.mark.parametrize("pid", [1, 2, 3])
def test_generators_cover_spec_and_are_valid(pid):
    p = PRESETS[pid]
    tests = generators.generate_tests(p["problem_type"], Constraints(**p["constraints"]))
    names = {t["name"] for t in tests}
    expected = {1: {"boundary_min", "boundary_max", "all_equal", "all_negative", "alternating_extremes", "overflow_32bit",
                    "off_by_one_edge", "large_quadratic_trap"},
                2: {"isolated_vertices", "disconnected_components", "bamboo_path", "star_graph", "minimal_single_node",
                    "dense_edge_boundary"},
                3: {"boundary_single_item", "zero_capacity_or_too_heavy", "anti_greedy_value", "anti_greedy_ratio",
                    "equal_weight_tiebreaker", "max_weight_boundary"}}[pid]
    assert expected <= names
    for t in tests:
        assert t["constraint_valid"], (t["name"], t["constraint_note"])
        assert t["targeted_misconception"] and t["explanation"]


def test_generators_are_deterministic():
    c = Constraints(**PRESETS[1]["constraints"])
    a = generators.generate_tests("array", c)
    b = generators.generate_tests("array", c)
    assert [t["input"] for t in a] == [t["input"] for t in b]


def test_special_generator_properties():
    c = Constraints(**PRESETS[1]["constraints"])
    t = {x["name"]: x for x in generators.generate_tests("array", c)}
    arr = generators.parse_array(t["overflow_32bit"]["input"])
    assert sum(arr) > 2**31 - 1
    assert max(generators.parse_array(t["all_negative"]["input"])) < 0
    first = generators.parse_array(t["off_by_one_edge"]["input"])
    assert first[0] == max(first) and ref_kadane(first) == first[0]
    last = generators.parse_array(t["off_by_one_edge_last"]["input"])
    assert last[-1] == max(last) and ref_kadane(last) == last[-1]
    assert generators.parse_array(t["large_quadratic_trap"]["input"]).__len__() == 40000
    g = Constraints(**PRESETS[2]["constraints"])
    gt = {x["name"]: x for x in generators.generate_tests("graph", g)}
    n, edges = generators.parse_graph(gt["isolated_vertices"]["input"])
    assert edges == []
    n, edges = generators.parse_graph(gt["disconnected_components"]["input"])
    assert ref_components(n, edges) == 4 and not any(1 in e and 4 in e for e in edges)
    n, edges = generators.parse_graph(gt["dense_edge_boundary"]["input"])
    assert len(edges) == g.m_max


# ------------------------------------------------------------ preset verification
@pytest.mark.parametrize("pid", [1, 2, 3])
def test_intended_matches_independent_reference(pid, runs):
    p, res = runs[pid]
    for t in res["tests"]:
        assert t["usable"], t["name"]
        assert int(t["expected_output"]) == reference_answer(p["problem_type"], t["input"]), t["name"]


def verdict(res, test_name, cid):
    tid = next(t["id"] for t in res["tests"] if t["name"] == test_name)
    return res["matrix"][tid][cid]["verdict"]


def test_preset1_kills(runs):
    _, res = runs[1]
    assert verdict(res, "overflow_32bit", "c1") == "WA"
    assert verdict(res, "all_negative", "c2") == "WA"
    assert verdict(res, "large_quadratic_trap", "c3") == "TLE"
    # candidates are right where they should be right
    assert verdict(res, "alternating_extremes", "c3") == "AC"
    assert verdict(res, "overflow_32bit", "c2") == "AC"
    assert verdict(res, "all_negative", "c1") == "AC"
    assert res["report"]["kill_score_pct"] == 100.0
    assert res["report"]["surviving_candidates"] == []


def test_preset1_quadratic_is_fast_on_intended(runs):
    _, res = runs[1]
    trap = next(t for t in res["tests"] if t["name"] == "large_quadratic_trap")
    assert trap["intended_ms"] < 100  # the O(N) intended solution is quick on the max-size input


def test_preset2_kills(runs):
    _, res = runs[2]
    assert verdict(res, "disconnected_components", "c1") == "WA"
    assert verdict(res, "isolated_vertices", "c2") == "WA"
    assert verdict(res, "isolated_vertices", "c1") == "AC"
    assert verdict(res, "disconnected_components", "c2") == "AC"
    assert res["report"]["kill_score_pct"] == 100.0


def test_preset3_kills(runs):
    _, res = runs[3]
    assert verdict(res, "anti_greedy_value", "c1") == "WA"
    assert verdict(res, "anti_greedy_ratio", "c2") == "WA"
    assert verdict(res, "anti_greedy_value", "c2") == "AC"
    assert verdict(res, "anti_greedy_ratio", "c1") == "AC"
    assert res["report"]["kill_score_pct"] == 100.0


@pytest.mark.parametrize("pid", [1, 2, 3])
def test_report_structure(pid, runs):
    _, res = runs[pid]
    r = res["report"]
    for k in ("total_tests", "valid_tests", "kill_score_pct", "surviving_candidates", "minimal_covering_tests",
              "misconception_summary", "recommendations"):
        assert k in r
    killers = {c["id"]: set(c["killed_by"]) for c in r["killed_candidates"]}
    covered = {cid for cid, ks in killers.items() if ks & set(r["minimal_covering_tests"])}
    assert covered == set(killers)  # the set cover reaches the same kill score
    assert "markdown" not in r  # markdown is added by the API layer
    md = runner.build_markdown(PRESETS[pid]["problem_type"], res, PRESETS[pid]["candidates"])
    assert "Kill matrix" in md and "KILLED" in md


def test_surviving_candidate_reported_as_coverage_gap():
    p = PRESETS[3]
    good_clone = {"id": "cx", "name": "correct clone", "language": "python", "misconception": "none",
                  "code": p["intended_code"]}
    res = runner.run_suite("knapsack", Constraints(**p["constraints"]),
                           {"language": "python", "code": p["intended_code"]}, p["candidates"] + [good_clone], 1.0)
    surv = [c["id"] for c in res["report"]["surviving_candidates"]]
    assert surv == ["cx"]
    assert res["report"]["kill_score_pct"] == round(100 * 2 / 3, 1)
    assert any("Coverage gap" in r for r in res["report"]["recommendations"])


# ------------------------------------------------------------------- runner
def test_runner_verdicts():
    assert runner.run_solution("python", "print(1+1)", "", 1.0)["verdict"] == "OK"
    assert runner.run_solution("python", "def (:", "", 1.0)["verdict"] == "CE"
    assert runner.run_solution("python", "import os", "", 1.0)["verdict"] == "CE"
    assert runner.run_solution("python", "while True:\n    pass", "", 0.5)["verdict"] == "TLE"
    assert runner.run_solution("python", "raise ValueError('x')", "", 1.0)["verdict"] == "RE"
    cpp_ok = "#include <iostream>\nint main(){int a,b;std::cin>>a>>b;std::cout<<a+b;}"
    r = runner.run_solution("cpp", cpp_ok, "2 3", 1.0)
    assert r["verdict"] == "OK" and r["stdout"].strip() == "5"
    assert runner.run_solution("cpp", "int main(){ return 1 }", "", 1.0)["verdict"] == "CE"
    assert runner.run_solution("cpp", "#include <iostream>\nint main(){ while(true){} }", "", 0.4)["verdict"] == "TLE"
    assert runner.run_solution("cpp", "#include <iostream>\nint main(){ int*p=nullptr; *p=1; }", "", 1.0)["verdict"] == "RE"
    big = runner.run_solution("python", "print('x'*2000000)", "", 2.0)
    assert big["verdict"] == "RE" and "Output limit" in big["stderr"]


def test_runner_blocks_file_writes_and_binary_cache():
    r = runner.run_solution("python", "import sys\nsys.stdout.write('hi')", "", 1.0)
    assert r["verdict"] == "OK"
    code = "#include <iostream>\nint main(){std::cout<<7;}"
    p1 = runner.prepare_program("cpp", code)
    p2 = runner.prepare_program("cpp", code)
    assert p1.argv == p2.argv and os.path.exists(p1.argv[0])


def test_token_normalised_compare():
    assert runner.same_tokens("1 2\n3", "1   2 3 \n")
    assert not runner.same_tokens("1 2", "1 3")


# ----------------------------------------------------------------- minimizer
def intended_of(p):
    return {"language": p["language"], "code": p["intended_code"]}


def assert_still_failing(ptype, cons, intended, cand, text):
    ok, note = generators.validate_input(ptype, cons, text)
    assert ok, note
    i = runner.run_solution(intended["language"], intended["code"], text, 2.0)
    c = runner.run_solution(cand["language"], cand["code"], text, 2.0)
    assert i["verdict"] == "OK"
    assert c["verdict"] != "OK" or not runner.same_tokens(i["stdout"], c["stdout"])


def test_minimize_knapsack(runs):
    p, res = runs[3]
    cons = Constraints(**p["constraints"])
    t = next(t for t in res["tests"] if t["name"] == "max_weight_boundary")
    cand = p["candidates"][0]
    out = minimizer.minimize("knapsack", cons, intended_of(p), cand, t["input"], 1.0)
    assert out["evaluations"] <= 60
    assert out["minimized_chars"] < out["original_chars"]
    assert out["constraint_valid"]
    assert out["steps"][0]["step"] == 0 and len(out["steps"]) >= 2
    assert set(out["steps"][0]) >= {"step", "size_metric", "char_len", "input_text", "intended_out", "candidate_out"}
    assert_still_failing("knapsack", cons, intended_of(p), cand, out["minimized_input"])
    assert generators.parse_knapsack(out["minimized_input"])[1].__len__() <= 3


def test_minimize_graph(runs):
    p, res = runs[2]
    cons = Constraints(**p["constraints"])
    t = next(t for t in res["tests"] if t["name"] == "disconnected_components")
    cand = p["candidates"][0]
    out = minimizer.minimize("graph", cons, intended_of(p), cand, t["input"], 1.0)
    n, edges = generators.parse_graph(out["minimized_input"])
    assert (n, len(edges)) == (3, 1)
    assert out["constraint_valid"]
    assert_still_failing("graph", cons, intended_of(p), cand, out["minimized_input"])


def test_minimize_array_overflow(runs):
    p, res = runs[1]
    cons = Constraints(**p["constraints"])
    t = next(t for t in res["tests"] if t["name"] == "overflow_32bit")
    cand = p["candidates"][0]
    out = minimizer.minimize("array", cons, intended_of(p), cand, t["input"], 1.0)
    assert out["evaluations"] <= 60 and out["constraint_valid"]
    assert out["minimized_chars"] < out["original_chars"]
    assert_still_failing("array", cons, intended_of(p), cand, out["minimized_input"])


def test_minimize_all_negative_reaches_single_element(runs):
    p, res = runs[1]
    cons = Constraints(**p["constraints"])
    t = next(t for t in res["tests"] if t["name"] == "all_negative")
    out = minimizer.minimize("array", cons, intended_of(p), p["candidates"][1], t["input"], 1.0)
    arr = generators.parse_array(out["minimized_input"])
    assert len(arr) == 1 and arr[0] < 0
    assert_still_failing("array", cons, intended_of(p), p["candidates"][1], out["minimized_input"])


def test_minimize_rejects_non_failing_input(runs):
    p, _ = runs[3]
    with pytest.raises(runner.ForgeError):
        minimizer.minimize("knapsack", Constraints(**p["constraints"]), intended_of(p), p["candidates"][0],
                           "1 10\n5 7\n", 1.0)


# -------------------------------------------------------------------- stress
def test_stress_five_tiers_preset3():
    p = PRESETS[3]
    out = runner.run_stress("knapsack", Constraints(**p["constraints"]), intended_of(p), p["candidates"], 1.5)
    assert len(out["points"]) == 5
    ns = [pt["n"] for pt in out["points"]]
    assert ns == sorted(ns) and ns[-1] == 100
    for pt in out["points"]:
        assert set(pt) >= {"n", "intended_ms", "intended_verdict", "candidates"}
        assert set(pt["candidates"]) == {"c1", "c2"}


def test_stress_detects_quadratic_growth_preset1():
    p = PRESETS[1]
    out = runner.run_stress("array", Constraints(**p["constraints"]), intended_of(p), [p["candidates"][2]], p["stress_timeout_s"])
    pts = out["points"]
    assert len(pts) == 5 and pts[-1]["n"] == 40000
    c = [pt["candidates"]["c3"] for pt in pts]
    assert c[-1]["ms"] > 10 * c[1]["ms"] or c[-1]["verdict"] == "TLE"
    assert pts[-1]["intended_ms"] < 100


# ------------------------------------------------------------------ analyzer
def test_analyzer_outputs():
    p = PRESETS[1]
    a = analyzer.analyze("cpp", p["intended_code"], "array")
    assert a["assumptions"] and a["modeled_misconceptions"]
    names = " ".join(m["name"] for m in a["modeled_misconceptions"]).lower()
    assert "overflow" in names and "zero" in names and "quadratic" in names
    assert "overflow_32bit" in a["recommended_strategies"]
    py = analyzer.analyze("python", PRESETS[3]["intended_code"], "knapsack")
    assert "anti_greedy_value" in py["recommended_strategies"]
    g = analyzer.analyze("cpp", PRESETS[2]["intended_code"], "graph")
    assert "disconnected_components" in g["recommended_strategies"]
    assert "recursion" in analyzer.extract_features("python", "def f(n):\n    return f(n-1)\n")


# ----------------------------------------------------------------------- API
def test_api_endpoints():
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient
    from backend.main import app

    client = TestClient(app)
    assert client.get("/").status_code == 200
    assert "AdversaryForge" in client.get("/").text
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/styles.css").status_code == 200
    h = client.get("/api/health").json()
    assert h == {"status": "ok", "gpp": True, "python": True}
    pr = client.get("/api/presets").json()
    assert len(pr) == 3 and {"id", "title", "description", "problem_type", "language", "constraints",
                            "intended_code", "candidates"} <= set(pr[0])
    p = pr[2]
    an = client.post("/api/analyze", json={"language": p["language"], "code": p["intended_code"],
                                           "problem_type": p["problem_type"]}).json()
    assert {"assumptions", "modeled_misconceptions", "recommended_strategies"} <= set(an)
    body = {"problem_type": p["problem_type"], "constraints": p["constraints"],
            "intended": {"language": p["language"], "code": p["intended_code"]},
            "candidates": p["candidates"], "timeout_s": 1.0}
    run = client.post("/api/run", json=body).json()
    assert {"tests", "matrix", "report"} <= set(run)
    assert {"total_tests", "valid_tests", "kill_score_pct", "surviving_candidates", "minimal_covering_tests",
            "misconception_summary", "recommendations"} <= set(run["report"])
    tid = next(t["id"] for t in run["tests"] if t["name"] == "anti_greedy_value")
    cell = run["matrix"][tid]["c1"]
    assert set(cell) == {"verdict", "runtime_ms", "output", "error", "killed"} and cell["killed"]
    t = next(t for t in run["tests"] if t["name"] == "anti_greedy_value")
    mini = client.post("/api/minimize", json={
        "problem_type": p["problem_type"], "constraints": p["constraints"],
        "intended": body["intended"], "candidate": p["candidates"][0], "failing_input": t["input"], "timeout_s": 1.0}).json()
    assert {"original_input", "minimized_input", "original_chars", "minimized_chars", "reduction_pct",
            "constraint_valid", "steps"} <= set(mini)
    stress = client.post("/api/stress", json={
        "problem_type": p["problem_type"], "constraints": p["constraints"], "intended": body["intended"],
        "candidates": p["candidates"], "timeout_s": 1.5}).json()
    assert len(stress["points"]) == 5
    tests = [{"name": x["name"], "input": x["input"], "expected_output": x["expected_output"],
              "targeted_misconception": x["targeted_misconception"], "explanation": x["explanation"]}
             for x in run["tests"] if x["constraint_valid"]]
    z = client.post("/api/export-zip", json={"tests": tests, "report_markdown": run["report"]["markdown"]})
    assert z.headers["content-type"] == "application/zip"
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert "tests/01.in" in names and "tests/01.out" in names and "AUDIT_REPORT.md" in names
    bad = client.post("/api/run", json={**body, "intended": {"language": "python", "code": "def ("}})
    assert bad.status_code == 422


def test_cli_preset3(tmp_path, capsys):
    from cli import forge_cli
    report = tmp_path / "audit.md"
    rc = forge_cli.main(["--preset", "3", "--minimize", "--stress", "--report", str(report)])
    out = capsys.readouterr().out
    assert rc == 0 and "DIFFERENTIAL KILL MATRIX" in out and "Kill score" in out
    assert report.exists() and "AdversaryForge Audit Report" in report.read_text()
