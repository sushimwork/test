# AdversaryForge

Adversarial test design and offline solution validation for competitive programming problem setters.
It analyses an intended solution, models likely wrong approaches, generates constraint-compliant targeted
tests, runs the intended solution against candidate solutions (real `g++` C++17 and Python 3 execution),
minimises failing inputs, stress-tests, and reports how strong the test suite really is.

No database, no auth, no Node build. FastAPI serves the zero-build frontend (Tailwind and Chart.js from CDN).

## 1. Run locally

Requirements: Python 3.10+, `g++` (C++17) on PATH, Linux or macOS recommended (Windows works, but the
resource limits are Linux-only).

```bash
pip install -r requirements.txt
uvicorn backend.main:app --host 0.0.0.0 --port 7860
```

Open http://localhost:7860. Preset 1 is loaded; press **Run Adversarial Suite**.

## 2. Run the tests

```bash
pytest -v
```

The suite uses no mocks: it compiles and executes every preset, checks the intended answers against
independent Python reference implementations, verifies every candidate fails where it should, and
exercises the validator, minimiser, stress mode, security checks, API contract and CLI.

## 3. Offline CLI

```bash
python -m cli.forge_cli --preset 1 --minimize --stress --report audit.md
```

Prints ASCII tables for the analysis, the differential kill matrix, minimised counterexamples and stress
timings, and writes `audit.md`. Custom problems:

```bash
python -m cli.forge_cli --problem-type array --intended sol.cpp --candidates a.cpp b.py \
    --constraints constraints.json --minimize
```

`constraints.json` uses the same fields as the Constraints tab (`n_min`, `n_max`, `val_min`, `val_max`,
`m_max`, `w_min`, `w_max`, `allow_negative`, `allow_duplicates`, `connected_only`, `stress_max_n`).

## 4. Push to GitHub

```bash
git init
git add .
git commit -m "AdversaryForge"
git branch -M main
git remote add origin https://github.com/<you>/adversaryforge.git
git push -u origin main
```

## 5. Deploy to Hugging Face Spaces (Docker SDK)

1. Create a new Space, choose **Docker** as the SDK, blank template, free CPU hardware (16 GB RAM).
2. Add this to the top of `README.md` in the Space repo:

   ```yaml
   ---
   title: AdversaryForge
   sdk: docker
   app_port: 7860
   ---
   ```
3. Push the repository to the Space (`git remote add space https://huggingface.co/spaces/<you>/adversaryforge`,
   then `git push space main`).
4. The Docker build installs `g++`, pre-compiles all C++ preset binaries, and starts uvicorn on port 7860.
   Render also works: the `CMD` honours `$PORT`.

## Safety model

* Static checks before anything runs: 32 KB code limit, C++ header allowlist and blocked tokens
  (`system(`, `popen(`, `fork(`, `exec*`, `asm`, `freopen(`), Python `ast` import and call allowlist.
* Execution limits (Linux): CPU time, 256 MB address space, no file writes, no core dumps; its own process
  group, killed with `SIGKILL` on timeout; output capped at 512 KB. No `RLIMIT_NPROC` on purpose (it is per UID).
* Compiled C++ binaries are cached by SHA-256 in `/tmp/forge_cache`.
* `/api/run`, `/api/minimize` and `/api/stress` share an `asyncio.Semaphore(2)`.

This is a hackathon-grade sandbox. For hostile public traffic, run the container with no network and a
read-only root filesystem.

## Layout

```
backend/main.py            FastAPI routes, static serving
backend/engine/            models, security, runner, analyzer, generators, minimizer, presets
cli/forge_cli.py           offline CLI
frontend/                  index.html, styles.css, app.js
tests/test_engine.py       pytest suite
```
