/* AdversaryForge frontend: vanilla ES6, same-origin API calls, no build step. */
"use strict";

const state = {
  presets: [],
  presetId: null,
  problem_type: "array",
  constraints: {},
  intended: { language: "cpp", code: "" },
  candidates: [],
  timeout_s: 1.0,
  stress_timeout_s: 1.5,
  run: null,
  analysis: null,
  minResult: null,
  minimized: [],
  stress: null,
  selected: null, // {tid, cid}
  leftTab: "intended",
  rightTab: "matrix",
  busy: 0,
  nextCandNum: 1,
};

let minChart = null;
let stressChart = null;

/* ------------------------------------------------------------- helpers */
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const clip = (s, n = 3000) => (String(s).length > n ? String(s).slice(0, n) + `\n... [${String(s).length - n} more chars not shown]` : String(s));

function toast(msg, kind = "err") {
  const t = document.createElement("div");
  t.className = `toast ${kind === "err" ? "toast-err" : "toast-ok"}`;
  t.textContent = msg;
  $("#toast-root").appendChild(t);
  setTimeout(() => t.remove(), kind === "err" ? 9000 : 3500);
}

function setBusy(delta, text) {
  state.busy += delta;
  const ind = $("#busy-indicator");
  if (state.busy > 0) {
    ind.classList.remove("hidden");
    ind.classList.add("inline-flex");
    if (text) $("#busy-text").textContent = text;
  } else {
    ind.classList.add("hidden");
    ind.classList.remove("inline-flex");
  }
  ["#btn-run", "#btn-analyze", "#btn-export"].forEach((s) => ($(s).disabled = state.busy > 0));
  ["#btn-run", "#btn-analyze", "#btn-export"].forEach((s) => $(s).classList.toggle("opacity-50", state.busy > 0));
}

async function api(path, body) {
  const opts = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const res = await fetch(path, opts);
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const j = await res.json();
      if (typeof j.detail === "string") detail = j.detail;
      else if (Array.isArray(j.detail)) detail = j.detail.map((d) => `${(d.loc || []).join(".")}: ${d.msg}`).join("; ");
    } catch (_) { /* keep statusText */ }
    throw new Error(detail);
  }
  return res;
}

function candidatePayload() {
  return state.candidates.map((c) => ({ id: c.id, name: c.name, language: c.language, misconception: c.misconception, code: c.code }));
}

function readConstraintsFromState() {
  const c = state.constraints;
  const num = (v, d) => (Number.isFinite(Number(v)) && v !== "" && v !== null ? Math.trunc(Number(v)) : d);
  const out = {
    n_min: num(c.n_min, 1), n_max: num(c.n_max, 100), val_min: num(c.val_min, -1000000000), val_max: num(c.val_max, 1000000000),
    m_max: num(c.m_max, 0), w_min: num(c.w_min, 1), w_max: num(c.w_max, 500),
    allow_negative: !!c.allow_negative, allow_duplicates: !!c.allow_duplicates, connected_only: !!c.connected_only,
  };
  if (c.stress_max_n !== null && c.stress_max_n !== undefined && c.stress_max_n !== "") out.stress_max_n = num(c.stress_max_n, out.n_max);
  return out;
}

function verdictBadge(v) {
  const map = { AC: "badge-ok", WA: "badge-bad", TLE: "badge-warn", RE: "badge-bad", CE: "badge-bad", "N/A": "badge-mute" };
  return `<span class="badge ${map[v] || "badge-mute"}">${esc(v)}</span>`;
}

/* ------------------------------------------------------------- startup */
async function init() {
  bindStaticEvents();
  try {
    const h = await (await api("/api/health")).json();
    $("#health-indicator").innerHTML = `<span class="${h.gpp ? "text-emerald-400" : "text-rose-400"}">g++ ${h.gpp ? "ready" : "missing"}</span> | <span class="text-emerald-400">python ready</span>`;
    if (!h.gpp) {
      const b = $("#warn-banner");
      b.textContent = "g++ was not found on the server: C++ solutions cannot be compiled. Install g++ or use Python solutions.";
      b.classList.remove("hidden");
    }
  } catch (e) {
    $("#health-indicator").innerHTML = `<span class="text-rose-400">backend unreachable</span>`;
  }
  try {
    state.presets = await (await api("/api/presets")).json();
  } catch (e) {
    toast("Could not load presets: " + e.message);
    return;
  }
  const sel = $("#preset-select");
  sel.innerHTML = state.presets.map((p) => `<option value="${p.id}">${esc(p.title)}</option>`).join("");
  loadPreset(state.presets[0].id);
}

function loadPreset(id) {
  const p = state.presets.find((x) => x.id === Number(id));
  if (!p) return;
  state.presetId = p.id;
  state.problem_type = p.problem_type;
  state.constraints = { ...p.constraints };
  state.intended = { language: p.language, code: p.intended_code };
  state.candidates = p.candidates.map((c) => ({ ...c }));
  state.timeout_s = p.timeout_s || 1.0;
  state.stress_timeout_s = p.stress_timeout_s || 1.5;
  state.nextCandNum = state.candidates.length + 1;
  state.run = state.analysis = state.minResult = state.stress = state.selected = null;
  state.minimized = [];
  $("#preset-select").value = String(p.id);
  renderLeft();
  renderRight();
}

function bindStaticEvents() {
  $("#preset-select").addEventListener("change", (e) => loadPreset(e.target.value));
  $("#btn-run").addEventListener("click", runSuite);
  $("#btn-analyze").addEventListener("click", analyzeIntended);
  $("#btn-export").addEventListener("click", exportZip);
  $$("#left-tabs .tab-btn").forEach((b) => b.addEventListener("click", () => { state.leftTab = b.dataset.tab; renderLeft(); }));
  $$("#right-tabs .tab-btn").forEach((b) => b.addEventListener("click", () => { state.rightTab = b.dataset.tab; renderRight(); }));
}

/* ----------------------------------------------------------- left pane */
function renderLeft() {
  $$("#left-tabs .tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === state.leftTab));
  const body = $("#left-body");
  if (state.leftTab === "intended") renderIntended(body);
  else if (state.leftTab === "candidates") renderCandidates(body);
  else renderConstraints(body);
}

function langSelect(id, value) {
  return `<select id="${id}" class="field !w-auto"><option value="cpp" ${value === "cpp" ? "selected" : ""}>C++17 (g++ -O2)</option><option value="python" ${value === "python" ? "selected" : ""}>Python 3</option></select>`;
}

function enableTabKey(ta) {
  ta.addEventListener("keydown", (e) => {
    if (e.key === "Tab") {
      e.preventDefault();
      const s = ta.selectionStart;
      ta.value = ta.value.slice(0, s) + "    " + ta.value.slice(ta.selectionEnd);
      ta.selectionStart = ta.selectionEnd = s + 4;
      ta.dispatchEvent(new Event("input"));
    }
  });
}

function renderIntended(body) {
  const preset = state.presets.find((p) => p.id === state.presetId);
  body.innerHTML = `
    <div class="flex items-center gap-3 mb-2">
      <span class="lbl !mb-0">Language</span>${langSelect("intended-lang", state.intended.language)}
      <span id="intended-size" class="ml-auto text-xs text-slate-500"></span>
    </div>
    ${preset ? `<p class="text-xs text-slate-400 mb-2">${esc(preset.description)}</p>` : ""}
    <textarea id="intended-code" class="code-area" rows="26" spellcheck="false"></textarea>`;
  const ta = $("#intended-code");
  ta.value = state.intended.code;
  const upd = () => { $("#intended-size").textContent = `${new Blob([ta.value]).size} bytes (limit 32768)`; };
  upd();
  ta.addEventListener("input", () => { state.intended.code = ta.value; upd(); });
  enableTabKey(ta);
  $("#intended-lang").addEventListener("change", (e) => { state.intended.language = e.target.value; });
}

function renderCandidates(body) {
  const cards = state.candidates.map((c, i) => `
    <div class="card mb-3" data-idx="${i}">
      <div class="flex items-center gap-2 mb-2">
        <input class="field cand-name" value="${esc(c.name)}" placeholder="Candidate name">
        ${langSelect(`cand-lang-${i}`, c.language).replace('class="field !w-auto"', 'class="field !w-auto cand-lang"')}
        <button class="cand-del px-2 py-1 text-xs rounded border border-rose-700 text-rose-300 hover:bg-rose-900/40">Delete</button>
      </div>
      <label class="lbl">Misconception tag</label>
      <input class="field cand-mis mb-2" value="${esc(c.misconception)}" placeholder="What incorrect assumption does this candidate embody?">
      <textarea class="code-area cand-code" rows="12" spellcheck="false"></textarea>
    </div>`).join("");
  body.innerHTML = `${cards || '<p class="text-sm text-slate-400 mb-3">No candidates yet. Add one to test the suite against it.</p>'}
    <button id="cand-add" class="px-3 py-1.5 text-sm rounded border border-emerald-600 text-emerald-300 hover:bg-emerald-900/30">+ Add candidate</button>`;
  $$(".card", body).forEach((card) => {
    const i = Number(card.dataset.idx);
    const c = state.candidates[i];
    const ta = $(".cand-code", card);
    ta.value = c.code;
    enableTabKey(ta);
    ta.addEventListener("input", () => { c.code = ta.value; });
    $(".cand-name", card).addEventListener("input", (e) => { c.name = e.target.value; });
    $(".cand-mis", card).addEventListener("input", (e) => { c.misconception = e.target.value; });
    $(".cand-lang", card).addEventListener("change", (e) => { c.language = e.target.value; });
    $(".cand-del", card).addEventListener("click", () => { state.candidates.splice(i, 1); renderLeft(); });
  });
  $("#cand-add").addEventListener("click", () => {
    const n = state.nextCandNum++;
    let id = `c${n}`;
    while (state.candidates.some((c) => c.id === id)) id = `c${state.nextCandNum++}`;
    state.candidates.push({
      id, name: `Candidate ${n}`, language: state.intended.language, misconception: "",
      code: state.intended.language === "cpp"
        ? '#include <bits/stdc++.h>\nusing namespace std;\n\nint main() {\n    // read the input and print the answer\n    return 0;\n}\n'
        : "import sys\n\n\ndef main():\n    data = sys.stdin.read().split()\n    print(0)\n\n\nmain()\n",
    });
    if (state.candidates.length > 8) { state.candidates.pop(); toast("At most 8 candidates are supported."); }
    renderLeft();
  });
}

function renderConstraints(body) {
  const c = state.constraints;
  const pt = state.problem_type;
  const numField = (key, label, show = true) => show ? `
    <div><label class="lbl">${label}</label><input type="number" class="field" data-key="${key}" value="${c[key] ?? ""}"></div>` : "";
  const chk = (key, label, show = true) => show ? `
    <label class="flex items-center gap-2 text-sm"><input type="checkbox" data-chk="${key}" ${c[key] ? "checked" : ""}> ${label}</label>` : "";
  body.innerHTML = `
    <div class="card mb-3">
      <label class="lbl">Problem domain (selects generators and validator)</label>
      <select id="pt-select" class="field">
        <option value="array" ${pt === "array" ? "selected" : ""}>array: N then N integers</option>
        <option value="graph" ${pt === "graph" ? "selected" : ""}>graph: N M then M undirected edges (1-indexed)</option>
        <option value="knapsack" ${pt === "knapsack" ? "selected" : ""}>knapsack: N W then N lines of weight value</option>
      </select>
    </div>
    <div class="card mb-3">
      <div class="grid grid-cols-2 gap-3">
        ${numField("n_min", "N min")}${numField("n_max", "N max")}
        ${numField("val_min", pt === "knapsack" ? "weight/value min" : "value min", pt !== "graph")}
        ${numField("val_max", pt === "knapsack" ? "weight/value max" : "value max", pt !== "graph")}
        ${numField("m_max", "M max (edges)", pt === "graph")}
        ${numField("w_min", "capacity W min", pt === "knapsack")}
        ${numField("w_max", "capacity W max", pt === "knapsack")}
        ${numField("stress_max_n", "stress max N")}
      </div>
      <div class="flex flex-col gap-2 mt-3">
        ${chk("allow_negative", "allow negative values", pt !== "graph")}
        ${chk("allow_duplicates", pt === "graph" ? "allow parallel edges" : (pt === "knapsack" ? "allow identical items" : "allow duplicate values"))}
        ${chk("connected_only", "graph must be connected", pt === "graph")}
      </div>
    </div>
    <div class="card">
      <div class="grid grid-cols-2 gap-3">
        <div><label class="lbl">Suite time limit (s)</label><input type="number" step="0.05" min="0.1" max="5" class="field" id="tl-run" value="${state.timeout_s}"></div>
        <div><label class="lbl">Stress time limit (s)</label><input type="number" step="0.05" min="0.1" max="5" class="field" id="tl-stress" value="${state.stress_timeout_s}"></div>
      </div>
      <p class="text-xs text-slate-500 mt-3">Tests that violate these constraints are flagged INVALID and are excluded from execution and from the kill score.</p>
    </div>`;
  $("#pt-select").addEventListener("change", (e) => { state.problem_type = e.target.value; renderLeft(); });
  $$("[data-key]", body).forEach((inp) => inp.addEventListener("input", () => { c[inp.dataset.key] = inp.value === "" ? "" : Number(inp.value); }));
  $$("[data-chk]", body).forEach((inp) => inp.addEventListener("change", () => { c[inp.dataset.chk] = inp.checked; }));
  $("#tl-run").addEventListener("input", (e) => { state.timeout_s = Number(e.target.value) || 1; });
  $("#tl-stress").addEventListener("input", (e) => { state.stress_timeout_s = Number(e.target.value) || 1.5; });
}

/* ---------------------------------------------------------- API actions */
async function runSuite() {
  if (!state.candidates.length) { toast("Add at least one candidate first."); state.leftTab = "candidates"; renderLeft(); return; }
  setBusy(1, "Compiling and running the differential suite...");
  try {
    const body = {
      problem_type: state.problem_type, constraints: readConstraintsFromState(), intended: state.intended,
      candidates: candidatePayload(), timeout_s: state.timeout_s,
    };
    const res = await (await api("/api/run", body)).json();
    state.run = res;
    state.analysis = res.report.analysis || state.analysis;
    state.minResult = null; state.minimized = []; state.stress = null; state.selected = null;
    state.rightTab = "matrix";
    toast(`Suite finished: kill score ${res.report.kill_score_pct}%`, "ok");
  } catch (e) {
    toast("Run failed: " + e.message);
  } finally {
    setBusy(-1);
    renderRight();
  }
}

async function analyzeIntended() {
  setBusy(1, "Analyzing intended solution...");
  try {
    state.analysis = await (await api("/api/analyze", { language: state.intended.language, code: state.intended.code, problem_type: state.problem_type })).json();
    state.rightTab = "report";
  } catch (e) {
    toast("Analyze failed: " + e.message);
  } finally {
    setBusy(-1);
    renderRight();
  }
}

async function minimizeSelected() {
  const sel = state.selected;
  if (!state.run || !sel) return;
  const test = state.run.tests.find((t) => t.id === sel.tid);
  const cand = state.candidates.find((c) => c.id === sel.cid);
  if (!test || !cand) return;
  setBusy(1, "Minimizing counterexample (max 60 evaluations)...");
  try {
    const body = {
      problem_type: state.problem_type, constraints: readConstraintsFromState(), intended: state.intended,
      candidate: { id: cand.id, name: cand.name, language: cand.language, misconception: cand.misconception, code: cand.code },
      failing_input: test.input, timeout_s: state.timeout_s,
    };
    const res = await (await api("/api/minimize", body)).json();
    res.label = `${test.name} vs ${cand.name}`;
    res.testName = test.name;
    res.candName = cand.name;
    res.stepIndex = res.steps.length - 1;
    state.minResult = res;
    state.minimized = state.minimized.filter((m) => m.label !== res.label).concat([res]);
    state.rightTab = "minimizer";
  } catch (e) {
    toast("Minimize failed: " + e.message);
  } finally {
    setBusy(-1);
    renderRight();
  }
}

async function runStress() {
  setBusy(1, "Running 5-tier stress test...");
  try {
    const body = {
      problem_type: state.problem_type, constraints: readConstraintsFromState(), intended: state.intended,
      candidates: candidatePayload(), timeout_s: state.stress_timeout_s,
    };
    state.stress = await (await api("/api/stress", body)).json();
    state.stress.timeout_s = state.stress_timeout_s;
  } catch (e) {
    toast("Stress test failed: " + e.message);
  } finally {
    setBusy(-1);
    renderRight();
  }
}

function fullMarkdown() {
  let md = state.run ? state.run.report.markdown : "# AdversaryForge Audit Report\n\nRun the adversarial suite first.\n";
  if (state.minimized.length) {
    md += "\n## Minimised counterexamples\n\n";
    state.minimized.forEach((m) => {
      md += `### ${m.label}\n\nReduced from ${m.original_chars} to ${m.minimized_chars} characters (${m.reduction_pct}% smaller), constraint valid: ${m.constraint_valid}.\n\n\`\`\`text\n${m.minimized_input.trim()}\n\`\`\`\n\n`;
    });
  }
  if (state.stress && state.stress.points.length) {
    md += "\n## Stress timings (ms)\n\n| N | Intended | " + state.candidates.map((c) => c.name || c.id).join(" | ") + " |\n|---|---|" + state.candidates.map(() => "---|").join("") + "\n";
    state.stress.points.forEach((p) => {
      md += `| ${p.n} | ${p.intended_ms} | ` + state.candidates.map((c) => { const r = p.candidates[c.id]; return r ? `${r.ms} (${r.verdict})` : "n/a"; }).join(" | ") + " |\n";
    });
  }
  return md;
}

function downloadBlob(blob, name) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.appendChild(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 500);
}

async function exportZip() {
  if (!state.run) { toast("Run the adversarial suite first."); return; }
  const tests = state.run.tests.filter((t) => t.constraint_valid && t.intended_verdict === "OK").map((t) => ({
    name: t.name, input: t.input, expected_output: t.expected_output,
    targeted_misconception: t.targeted_misconception, explanation: t.explanation,
  }));
  setBusy(1, "Building ZIP...");
  try {
    const res = await api("/api/export-zip", { tests, report_markdown: fullMarkdown() });
    downloadBlob(await res.blob(), "adversaryforge_suite.zip");
    toast("Exported adversaryforge_suite.zip", "ok");
  } catch (e) {
    toast("Export failed: " + e.message);
  } finally {
    setBusy(-1);
  }
}

/* ---------------------------------------------------------- right pane */
function renderRight() {
  if (minChart) { minChart.destroy(); minChart = null; }
  if (stressChart) { stressChart.destroy(); stressChart = null; }
  $$("#right-tabs .tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === state.rightTab));
  const body = $("#right-body");
  if (state.rightTab === "matrix") renderMatrix(body);
  else if (state.rightTab === "minimizer") renderMinimizer(body);
  else if (state.rightTab === "stress") renderStress(body);
  else renderReport(body);
}

function emptyState(text) {
  return `<div class="h-full flex items-center justify-center text-slate-500 text-sm text-center px-8">${text}</div>`;
}

function cellClass(cell) {
  if (cell.verdict === "N/A") return "cell-na";
  if (!cell.killed) return "cell-survived";
  return `cell-killed-${cell.verdict.toLowerCase()}`;
}

function renderMatrix(body) {
  const run = state.run;
  if (!run) { body.innerHTML = emptyState("Pick a preset and press <b class='mx-1'>Run Adversarial Suite</b> to generate targeted tests and run the differential kill matrix."); return; }
  const cands = state.candidates.filter((c) => run.matrix[run.tests[0].id] && run.matrix[run.tests[0].id][c.id]);
  const head = cands.map((c) => `<th class="max-w-[170px]"><div>${esc(c.name || c.id)}</div><div class="text-[10px] font-normal text-slate-500">${esc(c.language)}</div></th>`).join("");
  const rows = run.tests.map((t) => {
    const validBadge = t.constraint_valid ? `<span class="badge badge-ok" title="${esc(t.constraint_note)}">CONSTRAINT VALID</span>` : `<span class="badge badge-bad" title="${esc(t.constraint_note)}">INVALID</span>`;
    const cells = cands.map((c) => {
      const cell = run.matrix[t.id][c.id];
      const label = cell.verdict === "N/A" ? "N/A" : (cell.killed ? `KILLED ${cell.verdict}` : "SURVIVED AC");
      const sel = state.selected && state.selected.tid === t.id && state.selected.cid === c.id ? "selected" : "";
      return `<td><div class="cell ${cellClass(cell)} ${sel}" data-tid="${t.id}" data-cid="${c.id}"><div class="v">${label}</div><div class="ms">${cell.verdict === "N/A" ? "" : cell.runtime_ms + " ms"}</div></div></td>`;
    }).join("");
    return `<tr><td class="testcell"><div class="flex items-center gap-2 flex-wrap"><span class="font-semibold text-slate-100">${esc(t.name)}</span>${validBadge}</div>
      <div class="mt-1"><span class="badge badge-info whitespace-normal !text-left">${esc(t.targeted_misconception)}</span></div>
      <div class="text-[10px] text-slate-500 mt-1">N=${t.n} | ${t.chars} chars</div></td>${cells}</tr>`;
  }).join("");
  const r = run.report;
  body.innerHTML = `
    <div class="flex flex-wrap items-center gap-3 mb-3 text-sm">
      <span class="badge ${r.kill_score_pct >= 100 ? "badge-ok" : "badge-warn"} !text-sm">Kill score ${r.kill_score_pct}%</span>
      <span class="text-slate-400">${r.valid_tests}/${r.total_tests} usable tests</span>
      <span class="text-slate-400">${r.surviving_candidates.length} surviving candidate(s)</span>
      <span class="text-xs text-slate-500">Click any cell to inspect the diff.</span>
    </div>
    <div class="overflow-auto"><table class="matrix"><thead><tr><th>Adversarial test</th>${head}</tr></thead><tbody>${rows}</tbody></table></div>
    <div id="inspector" class="mt-4"></div>`;
  $$(".cell", body).forEach((el) => el.addEventListener("click", () => {
    state.selected = { tid: el.dataset.tid, cid: el.dataset.cid };
    $$(".cell", body).forEach((x) => x.classList.remove("selected"));
    el.classList.add("selected");
    renderInspector();
  }));
  renderInspector();
}

function renderInspector() {
  const box = $("#inspector");
  if (!box || !state.run || !state.selected) return;
  const { tid, cid } = state.selected;
  const test = state.run.tests.find((t) => t.id === tid);
  const cand = state.candidates.find((c) => c.id === cid);
  const cell = state.run.matrix[tid] && state.run.matrix[tid][cid];
  if (!test || !cand || !cell) { box.innerHTML = ""; return; }
  const canMin = cell.killed && cell.verdict !== "CE";
  box.innerHTML = `
    <div class="card">
      <div class="flex flex-wrap items-center gap-2 mb-3">
        <span class="font-semibold">Diff and Misconception Inspector</span>
        <span class="text-slate-400 text-sm">${esc(test.name)} vs ${esc(cand.name || cand.id)}</span>
        ${verdictBadge(cell.verdict)}<span class="text-xs text-slate-500">${cell.verdict === "N/A" ? "" : cell.runtime_ms + " ms"}</span>
        <button id="btn-min" class="ml-auto px-3 py-1.5 text-sm rounded bg-indigo-600 hover:bg-indigo-500 text-white ${canMin ? "" : "opacity-40 pointer-events-none"}">Minimize Counterexample</button>
      </div>
      <div class="grid grid-cols-1 xl:grid-cols-3 gap-3">
        <div><div class="lbl">Input (${test.chars} chars)</div><pre class="code-block">${esc(clip(test.input, 2500))}</pre></div>
        <div><div class="lbl">Intended output</div><pre class="code-block">${esc(test.expected_output || "(not executed)")}</pre></div>
        <div><div class="lbl">Candidate output</div><pre class="code-block ${cell.killed ? "!border-rose-800" : ""}">${esc(cell.output || (cell.verdict === "TLE" ? "(time limit exceeded)" : "(empty)"))}</pre>
          ${cell.error ? `<div class="lbl mt-2">stderr / note</div><pre class="code-block">${esc(cell.error)}</pre>` : ""}</div>
      </div>
      <div class="mt-3 text-sm space-y-1.5">
        <div><span class="lbl !inline">Why it breaks</span> ${esc(test.explanation)}</div>
        <div><span class="lbl !inline">Targeted misconception</span> ${esc(test.targeted_misconception)}</div>
        <div><span class="lbl !inline">Candidate's stated flaw</span> ${esc(cand.misconception || "n/a")}</div>
        <div><span class="lbl !inline">Constraint check</span> ${esc(test.constraint_note)}</div>
      </div>
    </div>`;
  $("#btn-min").addEventListener("click", minimizeSelected);
}

function renderMinimizer(body) {
  const m = state.minResult;
  if (!m) { body.innerHTML = emptyState("Open a killed cell in the Kill Matrix and press <b class='mx-1'>Minimize Counterexample</b> to shrink the failing input."); return; }
  const idx = Math.min(Math.max(m.stepIndex ?? m.steps.length - 1, 0), m.steps.length - 1);
  const s = m.steps[idx];
  const past = state.minimized.length > 1 ? `<div class="mb-3 flex flex-wrap gap-2">${state.minimized.map((x, i) => `<button class="past-min px-2 py-1 text-xs rounded border ${x === m ? "border-emerald-500 text-emerald-300" : "border-slate-700 text-slate-400"}" data-i="${i}">${esc(x.label)}</button>`).join("")}</div>` : "";
  body.innerHTML = `
    ${past}
    <div class="flex flex-wrap items-center gap-3 mb-3 text-sm">
      <span class="font-semibold">${esc(m.label)}</span>
      <span class="badge badge-info">${esc(m.failure_kind)}</span>
      <span class="badge badge-ok !text-sm">${m.reduction_pct}% smaller</span>
      <span class="badge ${m.constraint_valid ? "badge-ok" : "badge-bad"}" title="${esc(m.constraint_note)}">${m.constraint_valid ? "CONSTRAINT COMPLIANT" : "CONSTRAINT VIOLATION"}</span>
      <span class="text-slate-400">${m.original_chars} to ${m.minimized_chars} chars | ${m.evaluations} evaluations (cap 60)</span>
    </div>
    <div class="grid grid-cols-1 xl:grid-cols-2 gap-3 mb-4">
      <div><div class="lbl">Original failing input (${m.original_chars} chars)</div><pre class="code-block">${esc(clip(m.original_input, 2500))}</pre></div>
      <div><div class="lbl">Minimal counterexample (${m.minimized_chars} chars)</div><pre class="code-block !border-emerald-700">${esc(clip(m.minimized_input, 2500))}</pre></div>
    </div>
    <div class="card mb-4">
      <div class="flex items-center gap-3 mb-2"><span class="lbl !mb-0">Shrink step</span><span class="text-sm">${s.step} / ${m.steps.length - 1}</span><span class="text-xs text-slate-500">${esc(s.note || "")}</span></div>
      <input id="step-slider" type="range" min="0" max="${m.steps.length - 1}" value="${idx}">
      <div class="grid grid-cols-1 xl:grid-cols-3 gap-3 mt-3">
        <div><div class="lbl">Input at this step (size ${s.size_metric}, ${s.char_len} chars)</div><pre class="code-block">${esc(clip(s.input_text, 2000))}</pre></div>
        <div><div class="lbl">Intended output</div><pre class="code-block">${esc(s.intended_out)}</pre></div>
        <div><div class="lbl">Candidate output</div><pre class="code-block !border-rose-800">${esc(s.candidate_out)}</pre></div>
      </div>
    </div>
    <div class="card"><div class="lbl">Input size across shrink steps</div><div class="chart-box"><canvas id="min-chart"></canvas></div></div>`;
  $("#step-slider").addEventListener("input", (e) => {
    m.stepIndex = Number(e.target.value);
    if (minChart) { minChart.destroy(); minChart = null; }
    renderMinimizer(body);
  });
  $$(".past-min", body).forEach((b) => b.addEventListener("click", () => { state.minResult = state.minimized[Number(b.dataset.i)]; renderRight(); }));
  drawMinChart(m, idx);
}

function chartReady() {
  if (typeof Chart === "undefined") { toast("Chart.js failed to load from the CDN; charts are unavailable (data tables still work)."); return false; }
  Chart.defaults.color = "#94a3b8";
  Chart.defaults.borderColor = "#1e293b";
  return true;
}

function drawMinChart(m, idx) {
  const canvas = $("#min-chart");
  if (!canvas || !chartReady()) return;
  minChart = new Chart(canvas, {
    type: "line",
    data: {
      labels: m.steps.map((s) => s.step),
      datasets: [
        { label: "characters", data: m.steps.map((s) => s.char_len), borderColor: "#10b981", backgroundColor: "#10b981", yAxisID: "y", tension: 0.15,
          pointRadius: m.steps.map((_, i) => (i === idx ? 7 : 3)) },
        { label: "size metric (elements / items / N+M)", data: m.steps.map((s) => s.size_metric), borderColor: "#f59e0b", backgroundColor: "#f59e0b", yAxisID: "y1", tension: 0.15,
          pointRadius: m.steps.map((_, i) => (i === idx ? 7 : 3)) },
      ],
    },
    options: {
      responsive: true, maintainAspectRatio: false, animation: false,
      scales: {
        x: { title: { display: true, text: "accepted shrink step" } },
        y: { type: "logarithmic", position: "left", title: { display: true, text: "characters (log)" } },
        y1: { type: "logarithmic", position: "right", grid: { drawOnChartArea: false }, title: { display: true, text: "size metric (log)" } },
      },
    },
  });
}

function renderStress(body) {
  body.innerHTML = `
    <div class="flex flex-wrap items-center gap-3 mb-3">
      <button id="btn-stress" class="px-4 py-1.5 text-sm rounded bg-emerald-600 hover:bg-emerald-500 text-white font-semibold">Run 5-tier stress test</button>
      <span class="text-xs text-slate-500">Five progressively larger constraint-compliant datasets up to stress max N, time limit ${state.stress_timeout_s}s per run.</span>
    </div>
    <div id="stress-out"></div>`;
  $("#btn-stress").addEventListener("click", runStress);
  const st = state.stress;
  if (!st) { $("#stress-out").innerHTML = emptyState("No stress data yet."); return; }
  if (!st.points.length) { $("#stress-out").innerHTML = emptyState("No valid stress points could be generated for these constraints."); return; }
  const cands = state.candidates;
  const rows = st.points.map((p) => `<tr class="border-t border-slate-800"><td class="py-1.5 pr-3">${p.n}</td><td class="pr-3">${p.intended_ms} ms ${verdictBadge(p.intended_verdict)}</td>${cands.map((c) => {
    const r = p.candidates[c.id];
    return `<td class="pr-3">${r ? `${r.ms} ms ${verdictBadge(r.verdict)}` : "n/a"}</td>`;
  }).join("")}</tr>`).join("");
  $("#stress-out").innerHTML = `
    <div class="card mb-4"><div class="chart-box"><canvas id="stress-chart"></canvas></div>
      <p class="text-xs text-slate-500 mt-2">Red crosses mark time-limit-exceeded runs (plotted at the limit of ${st.timeout_s * 1000} ms).</p></div>
    <div class="card overflow-auto"><table class="w-full text-sm"><thead class="text-left text-slate-400 text-xs"><tr><th class="pb-1">N</th><th>Intended</th>${cands.map((c) => `<th>${esc(c.name || c.id)}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table></div>`;
  if (!chartReady()) return;
  const palette = ["#38bdf8", "#a78bfa", "#f472b6", "#fb923c", "#facc15", "#2dd4bf", "#f87171", "#c084fc"];
  const mk = (label, color, pts, getMs, getV) => ({
    label, data: pts.map(getMs), borderColor: color, backgroundColor: color, tension: 0.15,
    pointStyle: pts.map((p) => (getV(p) === "TLE" ? "crossRot" : "circle")),
    pointRadius: pts.map((p) => (getV(p) === "TLE" ? 9 : 4)),
    pointBorderColor: pts.map((p) => (getV(p) === "TLE" ? "#ef4444" : color)),
    pointBorderWidth: pts.map((p) => (getV(p) === "TLE" ? 3 : 1)),
  });
  const datasets = [mk("Intended", "#10b981", st.points, (p) => p.intended_ms, (p) => p.intended_verdict)];
  cands.forEach((c, i) => datasets.push(mk(c.name || c.id, palette[i % palette.length], st.points,
    (p) => (p.candidates[c.id] ? p.candidates[c.id].ms : null), (p) => (p.candidates[c.id] ? p.candidates[c.id].verdict : ""))));
  stressChart = new Chart($("#stress-chart"), {
    type: "line",
    data: { labels: st.points.map((p) => p.n), datasets },
    options: {
      responsive: true, maintainAspectRatio: false, animation: false,
      scales: { x: { title: { display: true, text: "input size N" } }, y: { beginAtZero: true, title: { display: true, text: "runtime (ms)" } } },
    },
  });
}

function renderReport(body) {
  const run = state.run;
  const an = state.analysis;
  let html = "";
  if (an) {
    html += `<div class="card mb-4"><div class="font-semibold mb-2">Static analysis of the intended solution</div>
      <div class="lbl">Assumptions requiring validation</div>
      <ul class="list-disc pl-5 text-sm space-y-1 mb-3">${an.assumptions.map((a) => `<li>${esc(a)}</li>`).join("")}</ul>
      <div class="lbl">Modeled incorrect approaches</div>
      <div class="grid grid-cols-1 xl:grid-cols-2 gap-3">${an.modeled_misconceptions.map((m) => `
        <div class="border border-slate-800 rounded p-2.5 bg-slate-900/50">
          <div class="flex items-center gap-2 mb-1"><span class="font-semibold text-sm">${esc(m.name)}</span><span class="badge badge-info">${esc(m.category)}</span><span class="badge ${m.likelihood === "high" ? "badge-bad" : (m.likelihood === "medium" ? "badge-warn" : "badge-mute")}">${esc(m.likelihood)}</span></div>
          <div class="text-xs text-slate-300 mb-1.5">${esc(m.flaw)}</div>
          <div class="flex flex-wrap gap-1">${m.recommended_strategies.map((s) => `<span class="badge badge-mute">${esc(s)}</span>`).join("")}</div>
        </div>`).join("")}</div></div>`;
  } else {
    html += `<div class="card mb-4 text-sm text-slate-400">Press <b>Analyze Intended</b> (or run the suite) to see assumptions and modeled misconceptions.</div>`;
  }
  if (run) {
    const r = run.report;
    html += `
      <div class="card mb-4">
        <div class="flex flex-wrap items-center gap-4 mb-3">
          <div><div class="lbl">Suite kill score</div><div class="text-3xl font-bold ${r.kill_score_pct >= 100 ? "text-emerald-400" : "text-amber-300"}">${r.kill_score_pct}%</div></div>
          <div class="text-sm text-slate-300">${r.killed_candidates.length} candidate(s) killed, ${r.surviving_candidates.length} survived<br><span class="text-slate-500">${r.valid_tests} usable of ${r.total_tests} generated tests</span></div>
        </div>
        <div class="lbl">Minimal covering test set (greedy set cover)</div>
        <div class="flex flex-wrap gap-1 mb-2">${r.minimal_covering_names.length ? r.minimal_covering_names.map((n) => `<span class="badge badge-ok">${esc(n)}</span>`).join("") : '<span class="text-sm text-slate-500">none</span>'}</div>
        <div class="text-xs text-slate-500">Redundant killer tests: ${r.redundant_tests.length} | tests that killed nothing: ${r.weak_tests.length}</div>
      </div>`;
    if (r.surviving_candidates.length) {
      html += `<div class="rounded-lg border border-amber-600 bg-amber-900/20 p-3 mb-4"><div class="font-semibold text-amber-300 mb-1">Coverage gap: uncovered weaknesses</div>
        <ul class="list-disc pl-5 text-sm space-y-1">${r.surviving_candidates.map((c) => `<li><b>${esc(c.name || c.id)}</b> passed every valid test. Flaw: ${esc(c.misconception || "n/a")}</li>`).join("")}</ul></div>`;
    }
    if (r.invalid_candidates && r.invalid_candidates.length) {
      html += `<div class="rounded-lg border border-rose-700 bg-rose-900/20 p-3 mb-4 text-sm"><b>Candidates that did not build:</b> ${r.invalid_candidates.map((c) => `${esc(c.name || c.id)} (${esc((c.error || "").slice(0, 160))})`).join("; ")}</div>`;
    }
    html += `<div class="card mb-4"><div class="font-semibold mb-2">Misconception coverage</div><table class="w-full text-sm"><tbody>${r.misconception_summary.map((g) => `
      <tr class="border-t border-slate-800 align-top"><td class="py-1.5 pr-3">${esc(g.misconception)}</td><td class="pr-3 whitespace-nowrap"><span class="badge ${g.status === "EXPOSED" ? "badge-ok" : "badge-warn"}">${esc(g.status)}</span></td><td class="text-xs text-slate-400">${esc(g.killed_candidates.join(", ") || "no candidate killed")}</td></tr>`).join("")}</tbody></table></div>
      <div class="card mb-4"><div class="font-semibold mb-2">Recommendations</div><ul class="list-disc pl-5 text-sm space-y-1.5">${r.recommendations.map((x) => `<li>${esc(x)}</li>`).join("") || "<li>No further recommendations.</li>"}</ul></div>
      <div class="card"><div class="flex items-center gap-3 mb-2"><span class="font-semibold">Markdown audit report</span>
        <button id="btn-dl-md" class="ml-auto px-3 py-1.5 text-sm rounded border border-slate-600 hover:bg-slate-800">Download AUDIT_REPORT.md</button></div>
        <pre class="code-block !max-h-96">${esc(fullMarkdown())}</pre></div>`;
  } else {
    html += `<div class="card text-sm text-slate-400">Run the adversarial suite to see the Test Effectiveness Report and the downloadable audit report.</div>`;
  }
  body.innerHTML = html;
  const dl = $("#btn-dl-md");
  if (dl) dl.addEventListener("click", () => downloadBlob(new Blob([fullMarkdown()], { type: "text/markdown" }), "AUDIT_REPORT.md"));
}

document.addEventListener("DOMContentLoaded", init);
