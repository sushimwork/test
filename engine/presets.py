"""Three verified presets plus a precompile helper used at Docker build time."""
from __future__ import annotations

import sys
from typing import Any, Dict, List

# ------------------------------------------------------------------ preset 1
P1_INTENDED = r"""#include <bits/stdc++.h>
using namespace std;

// Maximum subarray sum (non-empty), Kadane's algorithm, O(N), 64-bit.
int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);
    int n;
    if (!(cin >> n)) return 0;
    long long best = LLONG_MIN, cur = 0;
    for (int i = 0; i < n; i++) {
        long long x;
        cin >> x;
        cur = max(x, cur + x);
        best = max(best, cur);
    }
    cout << best << "\n";
    return 0;
}
"""

P1_A = r"""#include <bits/stdc++.h>
using namespace std;

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);
    int n;
    if (!(cin >> n)) return 0;
    int best = INT_MIN, cur = 0;      // BUG: 32-bit accumulators
    for (int i = 0; i < n; i++) {
        int x;
        cin >> x;
        cur = max(x, cur + x);
        best = max(best, cur);
    }
    cout << best << "\n";
    return 0;
}
"""

P1_B = r"""#include <bits/stdc++.h>
using namespace std;

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);
    int n;
    if (!(cin >> n)) return 0;
    long long best = 0, cur = 0;      // BUG: best starts at 0 (allows the empty subarray)
    for (int i = 0; i < n; i++) {
        long long x;
        cin >> x;
        cur = max(x, cur + x);
        best = max(best, cur);
    }
    cout << best << "\n";
    return 0;
}
"""

P1_C = r"""#include <bits/stdc++.h>
using namespace std;

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);
    int n;
    if (!(cin >> n)) return 0;
    vector<long long> pre(n + 1, 0);
    for (int i = 0; i < n; i++) {
        long long x;
        cin >> x;
        pre[i + 1] = pre[i] + x;
    }
    // BUG: tries every (i, j) pair, O(N^2), through a generic range-sum helper.
    function<long long(int, int)> rangeSum = [&](int l, int r) { return pre[r + 1] - pre[l]; };
    long long best = LLONG_MIN;
    for (int i = 0; i < n; i++)
        for (int j = i; j < n; j++)
            best = max(best, rangeSum(i, j));
    cout << best << "\n";
    return 0;
}
"""

# ------------------------------------------------------------------ preset 2
P2_INTENDED = r"""#include <bits/stdc++.h>
using namespace std;

// Size of the largest connected component. Iterative BFS from every unvisited vertex.
int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);
    int n, m;
    if (!(cin >> n >> m)) return 0;
    vector<vector<int>> adj(n + 1);
    for (int i = 0; i < m; i++) {
        int u, v;
        cin >> u >> v;
        adj[u].push_back(v);
        adj[v].push_back(u);
    }
    vector<char> vis(n + 1, 0);
    int best = 0;
    for (int s = 1; s <= n; s++) {
        if (vis[s]) continue;
        int size = 0;
        queue<int> q;
        q.push(s);
        vis[s] = 1;
        while (!q.empty()) {
            int u = q.front();
            q.pop();
            size++;
            for (int v : adj[u]) {
                if (!vis[v]) {
                    vis[v] = 1;
                    q.push(v);
                }
            }
        }
        best = max(best, size);
    }
    cout << best << "\n";
    return 0;
}
"""

P2_A = r"""#include <bits/stdc++.h>
using namespace std;

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);
    int n, m;
    if (!(cin >> n >> m)) return 0;
    vector<vector<int>> adj(n + 1);
    for (int i = 0; i < m; i++) {
        int u, v;
        cin >> u >> v;
        adj[u].push_back(v);
        adj[v].push_back(u);
    }
    vector<char> vis(n + 1, 0);
    int size = 0;
    queue<int> q;                     // BUG: only explores the component of vertex 1
    q.push(1);
    vis[1] = 1;
    while (!q.empty()) {
        int u = q.front();
        q.pop();
        size++;
        for (int v : adj[u]) {
            if (!vis[v]) {
                vis[v] = 1;
                q.push(v);
            }
        }
    }
    cout << size << "\n";
    return 0;
}
"""

P2_B = r"""#include <bits/stdc++.h>
using namespace std;

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);
    int n, m;
    if (!(cin >> n >> m)) return 0;
    map<int, vector<int>> adj;        // BUG: only vertices that appear in an edge exist
    for (int i = 0; i < m; i++) {
        int u, v;
        cin >> u >> v;
        adj[u].push_back(v);
        adj[v].push_back(u);
    }
    set<int> vis;
    int best = 0;
    for (auto &kv : adj) {
        int s = kv.first;
        if (vis.count(s)) continue;
        int size = 0;
        queue<int> q;
        q.push(s);
        vis.insert(s);
        while (!q.empty()) {
            int u = q.front();
            q.pop();
            size++;
            for (int v : adj[u]) {
                if (!vis.count(v)) {
                    vis.insert(v);
                    q.push(v);
                }
            }
        }
        best = max(best, size);
    }
    cout << best << "\n";
    return 0;
}
"""

# ------------------------------------------------------------------ preset 3
P3_INTENDED = '''import sys


def main():
    data = sys.stdin.read().split()
    n, cap = int(data[0]), int(data[1])
    dp = [0] * (cap + 1)
    idx = 2
    for _ in range(n):
        w, v = int(data[idx]), int(data[idx + 1])
        idx += 2
        for c in range(cap, w - 1, -1):
            if dp[c - w] + v > dp[c]:
                dp[c] = dp[c - w] + v
    print(dp[cap])


main()
'''

P3_A = '''import sys


def main():
    data = sys.stdin.read().split()
    n, cap = int(data[0]), int(data[1])
    items = [(int(data[2 + 2 * i]), int(data[3 + 2 * i])) for i in range(n)]
    items.sort(key=lambda it: -it[1])       # BUG: greedy by highest value
    total = 0
    for w, v in items:
        if w <= cap:
            cap -= w
            total += v
    print(total)


main()
'''

P3_B = '''import sys


def main():
    data = sys.stdin.read().split()
    n, cap = int(data[0]), int(data[1])
    items = [(int(data[2 + 2 * i]), int(data[3 + 2 * i])) for i in range(n)]
    items.sort(key=lambda it: -(it[1] / it[0]))   # BUG: greedy by value/weight ratio
    total = 0
    for w, v in items:
        if w <= cap:
            cap -= w
            total += v
    print(total)


main()
'''


def get_presets() -> List[Dict[str, Any]]:
    return [
        {
            "id": 1,
            "title": "Preset 1: Maximum Subarray Sum (overflow, init bug, O(N^2))",
            "description": "Non-empty maximum subarray sum. Intended is 64-bit Kadane O(N). Candidates: 32-bit int "
                           "overflow, best initialised to 0, and a naive quadratic enumeration that times out "
                           "(this preset uses a 0.4 s time limit).",
            "problem_type": "array",
            "language": "cpp",
            "timeout_s": 0.4,
            "stress_timeout_s": 0.8,
            "constraints": {"n_min": 1, "n_max": 40000, "val_min": -10**9, "val_max": 10**9, "m_max": 0,
                            "w_min": 1, "w_max": 500, "allow_negative": True, "allow_duplicates": True,
                            "connected_only": False, "stress_max_n": 40000},
            "intended_code": P1_INTENDED,
            "candidates": [
                {"id": "c1", "name": "A: 32-bit int overflow", "language": "cpp",
                 "misconception": "Accumulates the running sum in 32-bit int, so large sums wrap around.", "code": P1_A},
                {"id": "c2", "name": "B: zero-initialised best", "language": "cpp",
                 "misconception": "Initialises best = 0, which silently allows the empty subarray.", "code": P1_B},
                {"id": "c3", "name": "C: naive O(N^2) loops", "language": "cpp",
                 "misconception": "Enumerates every subarray, which is correct but too slow at N near 40000.", "code": P1_C},
            ],
        },
        {
            "id": 2,
            "title": "Preset 2: Largest Connected Component Size",
            "description": "Input: N M then M undirected 1-indexed edges. Intended runs BFS from every unvisited vertex. "
                           "Candidates assume connectivity from node 1, or ignore isolated vertices.",
            "problem_type": "graph",
            "language": "cpp",
            "timeout_s": 1.0,
            "stress_timeout_s": 1.5,
            "constraints": {"n_min": 1, "n_max": 5000, "val_min": 1, "val_max": 5000, "m_max": 10000,
                            "w_min": 1, "w_max": 500, "allow_negative": False, "allow_duplicates": False,
                            "connected_only": False, "stress_max_n": 5000},
            "intended_code": P2_INTENDED,
            "candidates": [
                {"id": "c1", "name": "A: assumes connected from node 1", "language": "cpp",
                 "misconception": "Runs a single BFS from vertex 1 and reports that component.", "code": P2_A},
                {"id": "c2", "name": "B: ignores isolated nodes", "language": "cpp",
                 "misconception": "Only visits vertices that appear in an edge, so M=0 gives 0.", "code": P2_B},
            ],
        },
        {
            "id": 3,
            "title": "Preset 3: 0/1 Knapsack Maximum Value (Python)",
            "description": "Input: N W then N lines of weight value. Intended is the 1D O(N*W) dynamic program. "
                           "Candidates are greedy by value and greedy by value/weight ratio.",
            "problem_type": "knapsack",
            "language": "python",
            "timeout_s": 1.0,
            "stress_timeout_s": 1.5,
            "constraints": {"n_min": 1, "n_max": 100, "val_min": 1, "val_max": 500, "m_max": 0,
                            "w_min": 1, "w_max": 500, "allow_negative": False, "allow_duplicates": True,
                            "connected_only": False, "stress_max_n": 100},
            "intended_code": P3_INTENDED,
            "candidates": [
                {"id": "c1", "name": "A: greedy by highest value", "language": "python",
                 "misconception": "Sorts items by value descending and takes whatever still fits.", "code": P3_A},
                {"id": "c2", "name": "B: greedy by value/weight ratio", "language": "python",
                 "misconception": "Sorts by value/weight ratio descending; the best ratio can block the optimum.", "code": P3_B},
            ],
        },
    ]


def precompile() -> int:
    """Compile every C++ preset program into the binary cache (used during docker build)."""
    from .runner import prepare_program

    failures = 0
    for p in get_presets():
        progs = [(p["language"], p["intended_code"])] + [(c["language"], c["code"]) for c in p["candidates"]]
        for lang, code in progs:
            if lang != "cpp":
                continue
            prog = prepare_program(lang, code)
            if not prog.ok:
                failures += 1
                print(f"precompile failed for preset {p['id']}: {prog.ce_message}", file=sys.stderr)
    print(f"precompile finished, failures={failures}")
    return failures


if __name__ == "__main__":
    if "--precompile" in sys.argv:
        sys.exit(1 if precompile() else 0)
    print("usage: python -m backend.engine.presets --precompile")
