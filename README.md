# PyRoboStudio

<!-- badges:start -->
[![PyPI Version](https://img.shields.io/pypi/v/pyrobostudio-sidecar?logo=pypi&logoColor=white)](https://pypi.org/project/pyrobostudio-sidecar/)
[![PyPI Downloads](https://img.shields.io/pypi/dm/pyrobostudio-sidecar?label=downloads%2Fmonth&logo=pypi&logoColor=white)](https://pypistats.org/packages/pyrobostudio-sidecar)
[![Python Versions](https://img.shields.io/badge/python-3.12%2B-blue?logo=python&logoColor=white)](https://pypi.org/project/pyrobostudio-sidecar/)
[![License](https://img.shields.io/github/license/Mullassery/PyRoboStudio)](https://github.com/Mullassery/PyRoboStudio/blob/main/LICENSE)

[![CI](https://github.com/Mullassery/PyRoboStudio/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Mullassery/PyRoboStudio/actions/workflows/ci.yml)

[![GitHub Stars](https://img.shields.io/github/stars/Mullassery/PyRoboStudio?style=social)](https://github.com/Mullassery/PyRoboStudio/stargazers)
[![GitHub Forks](https://img.shields.io/github/forks/Mullassery/PyRoboStudio?style=social)](https://github.com/Mullassery/PyRoboStudio/forks)
[![Last Commit](https://img.shields.io/github/last-commit/Mullassery/PyRoboStudio)](https://github.com/Mullassery/PyRoboStudio/commits/main)
[![Open Issues](https://img.shields.io/github/issues/Mullassery/PyRoboStudio)](https://github.com/Mullassery/PyRoboStudio/issues)
<!-- badges:end -->

Browser-based robotics visualization studio for the PyRobo* ecosystem — an
independent React workspace, a Python sidecar, and read-only adapters for the
Mullassery robotics repositories (PyRoboReplay, PyRoboFrames, PyRoboVision,
PyRoboSimulator, PyNetworkIntel, SyncFleet).

**Design posture:** read-only by design — the studio visualizes and
correlates; it never publishes to robots or writes to source repositories.
Simulated or derived data is always badged (`SIMULATED`/`DERIVED`), never
presented as measured. Honest status reporting over demo polish.

## What works today

- **Shell** — dockview workspace, layout save/restore, ⌘K command palette,
  dark/light themes, source switching (simulated ↔ sidecar) with live
  re-resolution and sidecar-lost detection.
- **Panels (10)** — ROS graph explorer (xyflow + ELK layout, namespace
  collapse, QoS edges), data inspector (bounded topic samples),
  3D world viewer (R3F + TF frame tree), terrain viewer (deck.gl H3
  confidence/conflict layers), replay timeline, charts (recharts),
  network topology (PyNetworkIntel subnet/device/service graph), mission
  timeline (manifest artifacts + causal events), track debugger
  (identity-colored bboxes + derived SE(lifecycle) events), stack overview
  (what each package handed over, evaluation scores included).
- **Sidecar** (FastAPI, port 8787) — recorded MCAP session serving, Foxglove
  WS on 9887 (conformance-tested), `/repos/*` read-only adapters for seven
  stores of the stack, mission manifest v1 with sha256 verification, per-adapter
  degradation in `/capabilities`.
- **Cross-view** — selection bus with per-panel mapping tables and explicit
  "not correlated" states; shared TimeBus (mission events drive replay).
- **Workspace export/import** — versioned JSON download/import via palette.

## Quickstart

The sidecar is published on PyPI as
[`pyrobostudio-sidecar`](https://pypi.org/project/pyrobostudio-sidecar/):

```sh
# sidecar — install from PyPI and serve 127.0.0.1:8787 (sample data is bundled)
pip install pyrobostudio-sidecar
pyrobostudio-sidecar                      # --host/--port, --fixtures DIR, --help
# or, from a checkout:
cd sidecar
uv sync
uv run python -m pyrobostudio_sidecar.make_fixture   # regenerates src/pyrobostudio_sidecar/fixtures
uv run uvicorn pyrobostudio_sidecar.server:app --port 8787

# frontend (Node 20+)
npm install
npm run dev        # http://localhost:5173, /api proxied to the sidecar
```

Open http://localhost:5173 — the shell boots against the simulated source;
switch to the sidecar source via ⌘K to see recorded fixture data.

### Open your own data

Give the sidecar the files the other packages wrote. This one opens a PyRoboSimulator recording,
a PyRoboFrames dataset, PyRoboVision tracks and scores, PyTerrainMap regions and a SyncFleet node:

```sh
pyrobostudio-sidecar \
  --recording run-42.mcap \
  --dataset datasets/run-42 \
  --tracks tracks.json \
  --eval-report eval_report.json \
  --terrain regions.json \
  --syncfleet ~/fleet/syncfleet.db
```

Each one is optional. As soon as you give one, the sample data is off: what you did not give
stays empty. `--world`, `--rosbag`, `--networkintel` and `--mission` work the same way.

## Tests

```sh
npm run typecheck          # tsc --noEmit
npx vitest run             # unit tests
npx playwright test        # E2E (starts vite + sidecar webServers)
cd sidecar && uv run pytest -q   # sidecar tests incl. security negatives
```

Benchmarks (real measured numbers, methodology, and limits):
`docs/benchmarks.md` — run `BENCH=1 npx vitest run src/test/bench-graph.spec.ts`,
`uv run --project sidecar python scripts/bench_sidecar.py`, `node scripts/soak.mjs 60`.

## Documentation

- `docs/roadmap.md` — phase-by-phase status with honest DONE/PARTIAL markers
- `docs/architecture/` — system architecture, visualization SDK, data-source
  contracts, security model (incl. vulnerability triage log)
- `docs/research/` — competitive analysis, library evaluation (licenses
  verified from wheels/upstream), per-repo adapter schemas
- `docs/decisions/` — ADRs, each recording verification evidence
- `docs/plugin-author-guide.md` — how to add a panel
- `docs/sidecar-deployment.md` — running the sidecar on macOS/Ubuntu (incl. the PyPI package)
- `docs/troubleshooting.md` — common failure modes and fixes
- `docs/benchmarks.md` — measured performance numbers

## Status

Phases 0–6 complete through the Phase 6 gate: research/architecture (0–1),
vertical slice (2), visualization foundation (3), repository adapters (4),
cross-view workflows (5), benchmark + harden (6). Known degraded paths are
documented, not hidden: live ROS mode requires Ubuntu + ROS 2 (macOS is
Tier 3); the SyncFleet annotation-sync spike stays behind a feature flag;
Foxglove WS sustained data-rate is unmeasured. Current open items and the
full phase history live in `docs/roadmap.md`.

## What is tested

**Well**: automated tests run the real code, including failures, against the real database or service it needs. **Partly**: only some paths are tested, or a local stand-in replaces the outside service. **No**: no automated test runs it. Try anything not marked **Well** with your own setup before you rely on it.

| Area | Tested | How | Not tested |
|---|---|---|---|
| Service behind the app (sidecar) | **Well** | 67 Python tests with real recordings and the Foxglove protocol | Long sessions; how much data per second it can send |
| Files from the other packages | **Well** | Python tests, and the hand-off check runs all seven packages on real files | Recordings of a real robot |
| Panels, selection, time line, export | **Partly** | 41 unit tests | Every panel in a browser |
| The whole app | **Partly** | 14 browser tests in Chromium, including losing the sidecar | Other browsers |
| Notes shared through SyncFleet | **Partly** | Unit tests of a trial version | Two real devices |
| Live ROS | **No** | No test | A real robot or ROS 2 machine |

Last checked: 2026-12-28.

## Repository layout

```
src/            React app (shell, panels, SDK, sources, state)
sidecar/        Python FastAPI sidecar + fixtures + tests
tests/e2e/      Playwright scenarios
scripts/        benchmark + soak scripts
docs/           architecture, research, ADRs, guides, benchmarks
```
