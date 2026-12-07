# Robotics Ecosystem Evolution — Phased Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended)
> or superpowers:executing-plans to implement this phase plan task-by-task. Steps use checkbox syntax.

**Goal:** Wire the seven existing robotics repos together per
`PHASE0_AUDIT.md` and `PHASE1_ARCHITECTURE.md` — no new repos, no rewrites.

**Architecture:** Contracts live with producers; integration is file/HTTP
exchanges through adapters; the MuJoCo backend becomes the authoritative sim;
PyRoboStudio is observation-only.

**Tech Stack:** Rust+PyO3 (PyRoboFrames/PyTerrainMap/pyroboreplay core),
Python FastAPI backend (sim), React 19 + Vite + r3f (Studio), Rust CLI (SyncFleet).

**Spec:** `robotics-ecosystem/PHASE0_AUDIT.md` (verified current state),
`robotics-ecosystem/PHASE1_ARCHITECTURE.md` (contracts).

## Global Constraints (from master prompt, exact)

- Do NOT create new repositories or shared runtime dependencies.
- Preserve all existing APIs, CI greenness, security (mTLS), ROS 2 compat, Apple Silicon compat.
- No fake implementations; every claim verified by test.
- Feature branch per repo (worktree); never push without explicit authorization.
- Branch naming: `ecosystem/{phase}` in each repo, e.g. `ecosystem/phase2-worldstate`.
- Baseline before changes: run each repo's own suite and record failures (known failures documented: 5 sim backend tests; 7 PyTerrainMap Rust tests) — only compare post-change test state to pre-change baseline.

## Review Focus (per phase verification)

- Same manifest + seed twice ⇒ identical entity IDs and initial state hash (Phase 2 test doubles as reproducibility regression).
- Any payload emitted without provenance is a bug (schema validations reject it).
- A missing service in Studio must show degraded state, never crash a panel (existing E2E pattern covers; extend).
- Timestamps cross repo boundaries convert units explicitly (audit found heterogeneous clocks) — test ns/µs/s round-trips per contract §2.

---

# Phase 2 — Simulator foundation (pyrobosimulator)

Work in: `pyrobosimulator` backend (`backend/src/`) + tests. Run: `cd backend && pytest -q`.

### Task 2.1: ScenarioManifest v1 schema + loader
**Files:** Create `backend/src/models/manifest.py`; Create
`backend/src/schemas/roboreco/manifest-v1.schema.json` (JSON mirror);
Modify `pyproject.toml` backend deps none (pydantic present).
- Fields: `schema_version`, `scenario_id`, `world_id`, `seed: u64`,
  `timestep_s`, `duration_s`, `geo_origin{lat,lon,alt}`,
  `entities[]` (name, type, spawn pose, collision, visual, dynamic),
  `obstacles[]`, `robots[]` (sensors with mount/frame/rate),
  `environment` (weather, lighting), `provenance{}` (types mirror
  PHASE1 §5 minus producer runtime fields).
- Loader classmethod `ScenarioManifest.from_yaml/from_dict`; JSON-schema validation test vs generated example.

- Steps: failing schema test → model + schema → pytest new → pytest suite (no regressions) → commit.

### Task 2.2: Deterministic seeded MuJoCo scenario builder
**Files:** Modify `backend/src/simulators/mujoco_backend.py` (reuse existing
spec-synthesis helpers; no physics changes); Create
`backend/src/services/scenario_runner.py`. Test:
`backend/tests/test_scenario_manifest_reproducibility.py`.
- Behavior: `ScenarioRunner.build(manifest)` → MuJoCo entities with
  `entity_id = "ent:" + uuid5(seed_nav, name)`; seeded spawn jitter via
  `np.random.default_rng(manifest.seed)`.
- Acceptance step: same manifest loaded twice ⇒ identical initial `qpos`,
  identical entity_id list (test).

### Task 2.3: `step()` loop runner records world-state + events
**Files:** extend `scenario_runner.py`; tests in
`backend/tests/test_scenario_runner_state.py`.
- Emits `worldstate-v1` dicts with `seq`, lifecycle events (spawn, collision
  from MuJoCo contact pair detection, agent goal reach), sim_time_s.

### Task 2.4: Ground-truth + calibration export
**Files:** extend `mujoco_backend.py` with
`get_ground_truth() -> {entity_id: {pose, bbox2d_per_camera}}` (project via existing `CameraIntrinsics`-equivalent computation in backend) and
`export_calibrations() -> {camera_name: sensors-v1 calibration block}`.
Create `backend/tests/test_mujoco_calibration_gt.py` (verify reprojection of a known cube each frame; verify intrinsics match spec synth values).

### Task 2.5: roboreco-v1 MCAP writer
**Files:** Create `backend/src/services/recorder.py` (+ `mcap>=1.2` optional dep in backend pyproject extras `[record]`).
- Channels per PHASE1 §6. Test `backend/tests/test_mcap_recording.py`: write 3 steps → read back with `mcap` reader; asserts channel set, per-event
  provenance-first record, sorted time.

### Task 2.6: Runtime mutation + env-change events
**Files:** extend `scenario_runner.py` with `add_entity()/remove_entity()` thin wrappers over existing `mujoco_backend.add_object/remove_object`,
+writes `env_changed`/`entity_added` events on the recorder + `world/state` channel updates.
Tests: add obstacle mid-run ⇒ collision against new obstacle occurs for ≥ one
agent within N steps given overlap; removal emits event.

### Task 2.7: FastAPI session router (replaces stub path for sessions)
**Files:** Create `backend/src/routers/sessions.py`; Modify
`backend/src/main.py` include; tests `backend/tests/test_sessions_api.py`.
- `POST /api/v1/sessions` `{manifest_yaml}` → runs ScenarioRunner headless in a
  background task; returns session id. `GET /api/v1/sessions/{id}` status.
  `GET /api/v1/sessions/{id}/recording` streams MCAP file. `GET .../events`
  SSE: emits live worldstate/sensor frames JSON (not just stored events).
- Auth: reuse existing JWT dep. Preserve existing metadata-only
  `/simulations` routes untouched.

### Task 2.8: GPS + thermal sensor generators (MuJoCo backend)
**Files:** extend `mujoco_backend.py` `get_gps_data()` (from `geo_origin` +
  pose, + config'd CEP noise) and `get_thermal_image()` (material emissivity
  path reused from SimulationEngine constants but rendered against scene entities).
- Tests mirroring existing sensor tests (determinism w/ seeded mocks).

### Phase 2 gate
- `cd backend && pytest -q`: ≥ baseline + new tests green (known failures may remain if pre-existing).
- Manual: `examples/record_scenario.py` recording exists and round-trips (mcap read).

---

# Phase 3 — Learning + Perception (PyRoboFrames, PyRoboVision)

### Task 3.1 (PyRoboFrames): MCAP→LeRobot converter for roboreco-v1
**Files:** Modify `python/pyroboframes/` add `roboreco.py`;
modify `_format_registry.py` register `roboreco-mcap`; tests
`tests/test_roboreco.py` with a 3-step fixture MCAP copied from the renderer repo via build step.
- Behavior: channel map → LeRobot features: `observation.images.{cam}` (video);
  `observation.state` (pose+vel); `action`; PLUS `annotations.gt.{ent_id}`
  (bbox floats), `annotations.obj3d.{ent_id} (3f32)`, `observation.timestamp_ns`,
  grouping by scenario; provenance written into dataset meta
  (`meta/info.json` → `dataset_provenance_sync` object, `scenario_id/seed/producer`).
- Converts sim teleport–driven episodes; no duplicate scene-gen logic.

### Task 3.2 (PyRoboFrames): provenance-aware dataset metadata + unit tests
- white-box test: converted dataset includes schema_version, seed,
  producer.version; roundtrip `RoboFrameDataset.from_path` loads with
  `dataset_provenance_sync` present and shapes as in master doc
  (`[batch, dim]`, `[batch, H, W, 3]`).

### Task 3.3 (PyRoboVision): MOT eval metrics module
**Files:** Create `src/pyrobovision/eval/mot_metrics.py`; tests
`src/pyrobovision/tests/test_mot_metrics.py`.
- API: `evaluate(gt_tracklets, pred_tracklets) -> {precision, recall, id_switches,
  mostly_tracked_ratio, fragmentations, mean_center_error_px}` IoU≥ 0.3 match (SORT-style);
  GT format = worldstate-v1 bbox2d sequences.
- Verifies ByteTrack + default tracker vs generated GT (incl. an occlusion fixture from existing tests).

### Task 3.4 (PyRoboVision): detection precision/recall + mAP-lite
**Files:** extend `eval/` with `detection_metrics.py` (IoU-matched precision/recall/F1 at confidence threshold sweep; AP via 11-pt interpolation). Tests.

### Task 3.5 (PyRoboVision): perturbation module
**Files:** Create `src/pyrobovision/eval/perturbation.py`:
`add_noise(img, σ)`, `motion_blur(img, kernel_len, deg)`, `brightness(img, gain)`, `contrast(img)`, all pure NumPy (no cv2 dependency beyond optional
`backend.py` pattern). Tests: each function ‑ inverts? no — property tests on shape/dtype/range + monotonic Δmetric sanity.

### Task 3.6 (PyRoboVision): reproducible report format `eval-report-v1`
**Files:** `src/pyrobovision/eval/report.py` — emits provenance-v1 + scenario
context + metrics + per-frame diagnostics; tests round-trip JSON.

### Phase 3 gate
- PyRoboFrames: `pytest tests/test_roboreco*.py` green; `pytest tests/ -q` no new
  failures. PyRoboVision: 314+ tests pass (baseline) + new modules.

---

# Phase 4 — Temporal terrain + forensic intelligence (PyTerrainMap, pyroboreplay)

### Task 4.1 (PyTerrainMap): full provenance on Python observations
**Files:** Modify `py crate py` `src/py_api.rs` observation + `python/pyterrain_map/…` adapters to pass through TemporalMetadata + `origin=simulation|real_world`
  + `schema_version` into `metadata` map; Postgres `trust_score` written.
  Tests: python adapter roundtrip w/ provenance; obs metadata lands in
  value_json/metadata columns.
### Task 4.2 (PyTerrainMap): wire `detect_changes()['python path' → Rust engine]
**Files:** Modify `src/py_query_functions.rs` detect_changes to call existing
`change_detection` engine; tests replacing stub-zero behavior.
### Task 4.3 (PyTerrainMap): route 4 more typed HTTP paths (`/observations/:id`, `/observations/list`, `/query/temporal`, `/query/spatial-temporal`)
Rust `server.rs` refactor dispatcher; integration tests in `tests/server_integration.rs`.
### Task 4.4 (pyroboreplay): ecosystem MCAP + manifest ingestion
**Files:** new `src/pyroboreplay/ecosystem.py` reading roboreco-v1 recordings → Session + MissionRecord mapping (mission start/end, xml events, ground
  truth tracks, world state frames); scenario manifest hash recorded.
Tests with Phase-2 fixture recording.
### Task 4.5 (pyroboreplay): sim-vs-recorded comparison + GT\ - vs perception compare
**Files:** new `src/pyroboreplay/gap_compare.py` — takes 2 recordings (sim +
  recorded mission bag/MCAP) + returns structured diff (timeline coverage,
  pose trajectories minADE via existing code path, event alignment gaps);
  plus compare GT channel vs imported detector output (reuses `forensics::analyze_detection_gaps` contract).
### Task 4.6 (pyroboreplay): robot_id from topic namespace; Header.stamp honored
- Introduce `default_robot_id` fallback from topic namespace prefix
  (`/robot2/...` → `robot2`); document in adapter; message header stamps used
  when present (existing `_stamp` fields retained into events where possible).
### Phase 4 gate: pyroboreplay full test suite + new module tests green;
  PyTerrainMap pytest suite green.

---

# Phase 5 — Distributed environmental intelligence (SyncFleet)

### Task 5.1: typed `terrain_obs` dataset contract validation
**Files:** Modify `src/storage/mod.rs`: optional per-dataset `validator`) via
`datasets.table_allowlist`-like new field `payload_schema TEXT` +
`validate_payload()` (serde_json into struct with required provenance fields), invoked in `apply_remote_operation` and CLI write path; `schema_version` strictness stays.
### Task 5.2: projection helper
**Files:** `src/cli/mod.rs` subcommand `dataset project <dataset>` → SQLite materialized table `projection_<dataset>` (latest state per `entity_id` by LWW policy), documented in docs; CLI tests.
### Task 5.3: observation provenance in causal metadata
- `causal_metadata` stays VV; payload gains provenance per contract §5. Test: terrain obs JSON (schema §3 fields) exchanged between 2 peers offline;
  `syncfleet sync`; conflict logged with inspectable provenance/confidence.
### Task 5.4: PyTerrainMap bridge upgrade to typed ops (+ pilot integration test vs real syncfleet binary — existing test pattern).
### Phase 5 gate: full rust + python suites; security tests (mTLS
  pinning/enrollment) unchanged & passing.

---

# Phase 6 — PyRoboStudio integration

### Task 6.1: Foxglove WS playback loop (close Studio Phase 7 roadmap item)
- frontend client subscribes 9887; verify with a follower-client E2E.
### Task 6.2: roboreco MCAP + worldstate panel wiring
- sidecar adapter `roboreco.py` (read recording path, mount via existing `repos.py`); 3D viewer: point cloud from `/sensors/lidar*`, camera planes from `/roboreco/sensors/cam*` (texture from jpeg payload), GT entity boxes overlay in `world3d.tsx`.
### Task 6.3: GT-vs-prediction overlay in track-debugger (source from PyRoboVision eval report file mount).
### Task 6.4: Fleet panel (consume existing `/repos/syncfleet/status` adapter API: peers, lag, conflicts — payload exists today, `syncfleet.py`).
### Task 6.5: Diagnostics panel (render `adapterStatus` bitmask + health, live/fixture labels; contract §8 boundary respected).
### Task 6.6: PyTerrainMap live HTTP adapter (proxy route in sidecar, feature-flagged; falls back to existing fixture source when server absent — degraded mode preserved and tested).
### Task 6.7: Roboreco live sim streaming: WS transport for desktop (3-5 Hz SSE frames). Frontend "Simulation View" pane: live entity boxes + entity list. Degrades to nothing if sim not running.
### Phase 6 gate: `npm run typecheck`, `npx vitest run`, `npx playwright test`, sidecar pytest all green with new panels; graceful degradation verified for each offline service (extend existing E2E pattern).

---

# Phase 7 — End-to-end reference scenario

**Location:** `robotics-ecosystem/scenarios/urban_pothole_run/`

Manifest: seeded urban world (`ScenarioBuilder.urban_street()` derivative via
manifest entities): robot, pedestrian agents, vehicle agents, 2 static
potholes (obstacles), 1 simulated failure event (pedestrian partially occludes
robot path change during final 25% duration).

1. `python scripts/run_scenario.py` — pyrobosimulator: build manifest scenario,
   record roboreco-v1 MCAP, assert reproducibility (run twice, compare state hashes & event hashes) → Phase 2 artifacts.
2. PyRoboFrames converter → LeRobot dataset with GT annotations + provenance.
3. PyRoboVision: run tracker vs GT for a chosen camera; emit eval-report-v1
   (precision/recall, ID switches, ADE).
4. PyTerrainMap: ingest pothole env-change observations via existing bridge
   (+ SyncFleet publish of 2 observations).
5. pyroboreplay: reconstruct; correlate: pedestrian occlusion event ↔ tracker
   ID handoff ↔ nav behavior change; emit finding referencing both channels.
6. SyncFleet: second peer reconciles the observations offline-later.
7. PyRoboStudio: open scenario workspace (recording mounted); E2E asserts
   Simulation/Perception/Terrain/Replay/Fleet panes show data from this
   single recording; pedestrian occlusion *highlighted* in replay timeline.
8. Reproducibility assertion: rerun 1–3 against committed manifest + compare
   dataset-level output hashes (data hash equality independent ofctime).

Exit criteria: script outputs all artifacts reachable through one run of `urban_pothole_run/make_all.sh`; integration README records caveats/limitations.
