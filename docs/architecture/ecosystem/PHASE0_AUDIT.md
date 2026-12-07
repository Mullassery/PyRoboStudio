# Phase 0 — Discovery Audit: Robotics Ecosystem (7 Repositories)

Verified 2026-11-07 against local clones at `~/Desktop/Projects/`. All findings
cited from actual source/tests; README claims were verified against code.
Status vocabulary: **VERIFIED** (implemented + tests pass) / **PARTIAL** /
**MISSING** / **STUB** (code exists but returns fabricated or empty results) /
**STALE** (docs claim, code says otherwise).

Repos inspected (all clean, on main):

| Repo (local dir) | Version | Test state (as verified/reported by inspection) |
|---|---|---|
| `pyrobosimulator` | 0.12.6 (Rust core) / 0.10.0 (backend pkg) | ~952 backend tests, **5 known-failing** per `docs/internal/ROADMAP_HONEST.md`; pip pkg + Gym adapter 38 tests; Rust inline tests |
| `PyRoboFrames` | 2.7.2 | 314–375 Python tests, 330 Rust `#[test]`, CI green; SimReady/USD feature has **0 tests** |
| `PyRoboVision` | — | **314 passed / 9 skipped verified live** during audit (1.24 s) |
| `PyTerrainMap` | 1.11.0 | 856 Rust tests (7 known-failing documented), 248 Python tests |
| `pyroboreplay` | — | 1,087 Rust `#[test]` (843 verified green per internal status), 39 Python tests |
| `SyncFleet` | 0.7.0 | ~70 Rust tests, 5 Python wrapper tests; offline-capable testbed |
| `PyRoboStudio` | 0.1.0-sidecar | 36 frontend unit + 13 Playwright E2E + 50 sidecar pytest |

---

## 1. Honest cross-cutting assessment

The seven repositories are **far more disjointed than their READMEs imply**.
Not one cross-repository data flow is implemented end-to-end. Sibling-repo
integration is "design intent" everywhere it appears (pyrobosimulator
`VISION.md:183`, PyTerrainMap CLAUDE.md, PyRoboFrames README). The integration
work is therefore primarily *contracting + adapters + a few targeted engine
extensions*, not rewrites. Each repo is individually strong in one layer and
stub-shaped exactly where the ecosystem plan needs bridges.

### The single most important structural fact
pyrobosimulator contains **three disconnected simulators**:

1. **Rust core** (`pyrobosimulator-core`, shipped to PyPI): toy forward-Euler
   physics, O(n²) sphere collisions, RocksDB event log, SDF export. Not MuJoCo.
2. **Backend `SimulationEngine`** (FastAPI service): position-parameterized
   procedural sensors, obstacles spawned but **never consulted by physics**,
   agents are `int`-keyed. Gaps into the MuJoCo backend.
3. **MuJoCo backend** (`backend/src/simulators/mujoco_backend.py`, 35 tests):
   the only real physics + real raycast sensors (camera via `mujoco.Renderer`,
   LiDAR via `mj_ray`, proper IMU) — **but has no HTTP/runtime surface** and
   nothing records its output.

"Preserve existing functionality" here means: keep all three, but make the
MuJoCo backend the authoritative world-state engine and build the ecosystem
contracts around it.

---

## 2. Ownership matrix (current, code-verified)

| Capability | Owner | Current state |
|---|---|---|
| Authoritative physics/world state | pyrobosimulator (MuJoCo backend) | PARTIAL — real MuJoCo; no canonical entity registry, no HTTP surface, no scenario manifests |
| Synthetic sensor generation (RGB/depth/LiDAR/thermal) | pyrobosimulator | PARTIAL — real in MuJoCo; positional-only in SimulationEngine; no IMU→GPS data (GPS = spec only); no calibration export |
| Ground-truth poses | pyrobosimulator | MISSING — no GT generator despite `GROUND_TRUTH_POSE` sensor enum |
| Learning datasets (LeRobot v3 et al.) | PyRoboFrames | VERIFIED coredataloader; annotation/GT/provenance schemas MISSING |
| Perception: tracking/occlusion/prediction | PyRoboVision | VERIFIED (Kalman/Hungarian, ByteTrack, ADE/FDE/minADE) |
| Perception evaluation harness | PyRoboVision | MISSING — no MOTA/IDF1/ID-switch, no GT-vs-pred, no perturbations; own competitive-intel ranks this top gap |
| Sensor fusion (IMU/GPS, depth↔LiDAR) | PyRoboVision | VERIFIED but simple (separate IMU/GP corrections, flat-earth) |
| Persistent spatial observations | PyTerrainMap | VERIFIED core (append-only, H3 res 9, decay, Postgres); Python obs schema reduced; Python change-detection = STUB (zeros) |
| Temporal terrain queries/changes | PyTerrainMap | VERIFIED Rust-side; Python path bypasses H3 + decay |
| Historical reconstruction | pyroboreplay | PARTIAL — verified event-level replay manifest (bit-identical), MCAP/Rerun (text-only) export; `compare` CLI = STUB; reality-gap CLI wired to empty data |
| ROS 2 decoding/forensics | pyroboreplay | VERIFIED (CDR LE, 5 message types, real fixture bags) |
| Distributed state sync | SyncFleet | VERIFIED (mTLS 1.3, pinning, sf1 tokens, version-vector delta, spool, daemon/backoff); payloads opaque JSON; **no projection/query layer**, typed validation MISSING |
| Fleet↔terrain exchange | PyTerrainMap→SyncFleet | PARTIAL — real `SyncFleetBridge` recording ops via `dataset apply` (tested vs real binary); auto-capture/materialization/opened TODOs |
| Unified observability UI | PyRoboStudio | PARTIAL — 9 panels, sidecar adapters for 6 repos (all **fixture-backed**); Foxglove WS served on 9887 but **frontend never connects** (HTTP polling only); no fleet view, no diagnostics view, no point cloud/RGB rendering; worldsim adapter = `world_spec.json` reader |

---

## 3. Gap analysis vs. the master engineering prompt

### 5.1 pyrobosimulator
- Scenario manifests/versioning/reproducible seeds: **MISSING** (seed only in
  `SimulatorConfig.seed`/backend RNG; `random_world()` unseeded; scenario IDs
  are `scenario_{n}` counters; the pip `WorldSpec` is AI-generated via
  Claude API calls and untested live).
- Canonical world state / stable entity IDs: **MISSING** (int-keyed agents in
  engine, UUIDs in Rust core; no shared namespace; no entity registry).
- Runtime object insertion/removal via API: MISSING at HTTP layer (exists only
  inside MuJoCo backend internals).
- Dynamic terrain/environment mutation events: MISSING.
- Collision-vs-visual separation: PARTIAL (sphere physics; `Mesh.collision_enabled`
  and `ObjectDefinition.physics_enabled` flags exist, unused data-wise).
- Ground-truth annotations/export: MISSING.
- Recording to file (HDF5/Zarr) exists behind optional imports; **MCAP and
  LeRobot export: MISSING**; nothing wires recording into the engine loop.
- GPS: data generation MISSING (spec only). Thermal in MuJoCo backend: MISSING
  (only SimulationEngine positional thermal).
- SSE: replays stored events, not live ticks (PARTIAL).
- The `/api/v1/simulations` router is metadata-only and never runs the engine
  (status hardcoded; `created_at` hardcoded 2024-07-29) — **STUB**.

### 5.2 PyRoboFrames
- Simulator-observation ingestion: MISSING (no MuJoCo/sim adapters; OpenUSD
  SimReady support ships with placeholder joints/camera frames and no tests —
  a toehold, not a bridge).
- Ground-truth association (bbox/segmentation/2D/3D positions): schema-driven
  readers would pass float features through, but no annotation schema, no
  validation, no writers. MISSING.
- Scenario/provenance metadata (scenario ID, sim-vs-real, config lineage):
  MISSING (`DatasetManifest` versioning tool is the closest analog).
- Multi-modal temporal alignment infra: partially present via LeRobot
  `delta_timestamps`/`tolerance_s` (VERIFIED).

### 5.3 PyRoboVision
- GT-vs-pred evaluation, precision/recall, mAP, ID switches, latency, fusion
  consistency: MISSING (only ADE/FDE/minADE exist). Its own roadmap item
  ("MOT17 eval harness + metrics module") aligns with the master prompt.
- Perturbation simulation (motion blur, noise, lighting): MISSING (only
  demonstration-noise augmentation in the learning module).
- ONNX **runtime** detector loading: MISSING (export path implemented but
  untested; no inference loader).
- Occlusion re-association uses stale last bbox instead of Kalman-predicted
  state (documented, tested-around).
- STUB risk: `DepthEstimator "heuristic"` backend is a real placeholder.

### 5.4 PyTerrainMap
- Observation provenance (sim vs real, model/detector version, schema
  versioning): MISSING — `trust_score` column reserved and never written;
  Python schema lacks id/elevation/temporal metadata.
- Duplicate/conflict policy on the live store: MISSING (no dedup; conflict
  resolver operates on abstract `TemporalPoint`, not the observation store).
- Terrain-change events implemented Rust-side (`change_detection/`, 18 tests)
  but Python `detect_changes()` is an STUB returning zeros.
- Historical reconstruction APIs exist (time-travel snapshots, diffs) but
  Python Query engine bypasses H3/decay (documented radians-bug history).
- 9 of 14 typed HTTP routes return 404 (dispatcher routes only 5).
- Gaussian splat: decay no-op, semantics placeholder, frontier value
  hardcoded 0.5 (documented).

### 5.5 pyroboreplay
- Two-run comparison: `compare` CLI is a STUB print.
- Reality-gap engine wired to **deliberately empty** data in CLI (analyzers
  themselves tested on synthetic fixtures).
- Scenario manifests/seeds/simulator-version metadata: MISSING (event-level
  `ReplayManifest` hashes verified-identical replay only).
- MCAP not readable through `Mission.from_ros_bag` (db3 only); MCAP
  read-only without decoding via Phase-14 adapter.
- Multi-robot: model exists (events, coordination analyzer) but bag adapter
  hardcodes `robot_id="robot_1"` and discards embedded `Header.stamp`.
- Perception-vs-ground-truth comparison: MISSING (no GT channel concept).
- Rerun export: text-log only (no images/points).

### 5.6 SyncFleet
- Terrain-observation exchange: **zero new schema work needed** (opaque JSON
  payloads) but typed payload validation, H3/dataset projection, and bulk/time-
  series indexing are MISSING; `entity_id` has no time-series mode.
- Projection from op journal to queryable materialized state: MISSING
  (PyStudio reads the SQLite journal read-only — no projection on that side
  either).
- mDNS interface binding: dead config knob (verified); CRDT: correctly
  documented as roadmap-only; both must remain "not claimed".
- Security caveats to preserve: per-(peer,dataset) authz, single-use sf1
  tokens, checksums; unsigned legacy `peer pair` token still exists.

### 5.7 PyRoboStudio
- Fleet view: MISSING although the SyncFleet adapter (lag/stale/conflicts)
  and PyTerrainMap multi-robot fixture data exist — slot is empty.
- Diagnostics view: `adapterStatus` payload served and never rendered.
- Live Foxglove WS consumption: MISSING on frontend (9887 served, unused).
- Point cloud/LiDAR/depth/RGB rendering: MISSING (camera overlay = colored
  plane placeholder; urdf-loader unused).
- 3 panels bypass the DataSource abstraction with raw `/api` fetches.
- PyTerrainMap live HTTP adapter: MISSING (fixtures only).
- Ground-truth vs predicted overlay: track-debugger renders synthetic
  identity-hued boxes on a synthetic plane — no real comparison view.

---

## 4. Contract-relevant facts (for Phase 1)

**Time:** MuJoCo backend stamps sim-time seconds (`_data.time`); SimulationEngine
events sim-seconds; WS frames `timestamp_ms`; PyTerrainMap µs+`TemporalMetadata`
(5-slot clock provenance, `ClockSource` enums); pyroboreplay bag-ns → UTC +
Phase-14 5 TimeModels + `ClockOffset` machinery. **No unified clock convention
exists anywhere; SequenceNumbers exist only in frame_id.**

**Coordinates:** pyrobosimulator single unnamed world frame (x,y bounds, z=0),
quaternions (x,y,z,w) by convention; MuJoCo internals (w,x,y,z); PyTerrainMap
WGS84 + H3 res 9 + ENU↔geodetic via user origin; PyRoboVision pixels + metric
meters after back-projection; pyroboreplay Pose + Location{x,y,z}.

**Existing message conventions to reuse** (per master prompt "prefer existing"):
- pyrobosimulator `WorldFrame`/`AgentFrame`/`SensorData` MessagePack WS payloads.
- pyroboreplay 20-variant `MissionEvent` + `MissionRecord` (+ MCAP schema
  `pyroboreplay.Event`, `/events/<sensor>` + `/failures` channels).
- PyTerrainMap `Observation` + `SubmitObservationRequest` + `TemporalMetadata`.
- SyncFleet `Operation{dataset_id, entity_id, op_type, schema_version, payload,
  causal_metadata}` — generic envelope, ideal contract carrier.
- PyRoboFrames LeRobot v3 `meta/info.json` features + GR00T `modality.json`.

**Venue decision (to finalize in Phase 1):** contracts should live in the
lowest-dependency artifact possible. Options: (a) JSON Schemas under each
owner repo (fault-vertex: each producer validates own output), (b) MCAP schema
registry in pyroboreplay (already the only MCAP writer today), (c) a "contracts"
docs+schema set inside PyRoboStudio docs (it already holds per-repo adapter
schemas under `docs/research/repos/adapter-schemas.md`). Recommended:
**JSON Schemas versioned in each producing repo + mirrored catalog in
PyRoboStudio docs** — no new shared runtime dependency, matching the existing
"sidecar reads files/adapters" pattern.

---

## 5. Key open questions for Phase 1 planning

1. How much work targets the MuJoCo backend vs the FastAPI `SimulationEngine`?
   Ecosystem value concentrates in adding: manifest-driven MuJoCo scenarios,
   GT poses, calibration export, and an HTTP bridge that runs it. The
   SimulationEngine's router layer is metadata-only and advancing it is
   largely cosmetic for this plan.
2. Recording format for the authoritative sim: pyroboreplay already writes
   MCAP (`pyroboreplay.Event` schema) and PyRoboFrames already reads MCAP +
   ROS2 bags. Making the sim emit MCAP with matching channels would create the
   first real end-to-end flow (sim → frames/replay) with purely existing
   readers on the consuming side.
3. PyStudio's "no WS client" gap: the fastest path to live views is closing its
   own Phase 7 roadmap item (WS playback loop) before building fleet/diagnosis
   panels on top of HTTP polling.
4. PyRoboVision metrics module and PyTerrainMap Python-side change detection
   are both small, isolated additions with high ecosystem payoff.

---

## 6. Prior integration artifacts that already exist (do not duplicate)

- `pyroboreplay` loads PyTerrainMap grid JSON (`src/core/pyterrainmap.rs`).
- `pyroboreplay` has AlpaSim ASL + Alpamayo ingestion with ground-truth tracks.
- `pyterrain_map/ros/` duck-typed ROS bridge for LiDAR/GPS/IMU/odom/RGB/thermal.
- `pyterrain_map/syncfleet.SyncFleetBridge` → real `dataset apply` ops, tested.
- `pyterrain_map/adapters/` RoboticsDataFrameAdapter (PyRoboFrames) +
  VisionModelAwareAdapter (PyRoboVision), thin.
- `PyRoboStudio` sidecar fixtures+adapters per repo (`repos.py:62-67`).
- pyrobosimulator `ROS2Bridge.export_world` → SDF 1.9 (tested).
