# Phase 1 — Shared Interoperability Contracts & Architecture (v1)

Derived from the Phase 0 audit (`PHASE0_AUDIT.md`). Principle: **extend
existing formats, never invent competing ones**. Every contract below either
reuses an existing estate artifact verbatim or names the minimal delta.

## 0. Contract venue decision

- **JSON Schemas live in producing repos** (each producer validates its own
  output; consumers validate on read).
- **A mirrored catalog lives in PyRoboStudio** `docs/architecture/contracts/`
  (it already hosts `docs/research/repos/adapter-schemas.md`).
- No shared runtime package. Adapters convert at boundaries. Version
  identifiers: `*_v{major}` in schema `$id`, breaking mirrors bump schema
  version in SyncFleet ops and MCAP payloads.

## 1. World State Contract — `worldstate-v1`

Owner: pyrobosimulator (MuJoCo backend). Modeled on the existing MessagePack
`WorldFrame`/`AgentFrame` shape (`backend/src/services/frame_streaming.py`)
plus lifecycle/provenance fields the audit found missing.

```jsonc
{
  "scenario_id": "string (manifest-scoped, stable)",
  "world_id": "string",
  "sim_time_s": 12.032,            // authoritative (f64 sim seconds)
  "seq": 42,                        // monotonic per session
  "clock_domain": "sim",
  "frame": "world",
  "entities": [{
    "entity_id": "ent:{uuid5, deterministic from manifest name}",
    "entity_type": "robot|human|vehicle|obstacle|static",
    "pose": { "position": [x,y,z] m, "quaternion_xyzw": [x,y,z,w],
              "frame": "world" },
    "collision": { "kind": "sphere|box|mesh", "radius": "m (sphere)",
                   "mesh_ref": "string|null" },
    "visual_ref": { "kind": "color|mesh", "ref": "string|null" },
    "dynamic": { "linear_velocity": [x,y,z], "state": "string" }
  }],
  "events": [{                      // lifecycle + collision events since last seq
    "ts_sim_s": f64, "seq": u64, "kind":
      "entity_added|entity_removed|collision|goal_reached|env_changed",
    "entity_ids": ["..."], "data": { }
  }]
}
```

Rules:
- `collision` never derived from `visual_ref`; collision geometry is set at
  spawn from manifest (`collision` block) — no runtime visual overwrite.
- `entity_id` is stable across steps; uuid5 keyed by manifest name so same
  manifest + seed ⇒ identical IDs.

## 2. Temporal Contract — convention, no new schema

| Domain | Unit | Owner of conversion |
|---|---|---|
| Sim internal | seconds (f64, MuJoCo `_data.time`) | pyrobosimulator |
| MCAP recordings | ns since epoch, log/publish time | recorder; packet timestamps carry both `data.sim_time_s` and log-time |
| ROS 2 / pyroboreplay | bag timestamp (init64 ns) → UTC | pyroboreplay Phase-14 machinery (reuse) |
| PyTerrainMap | µs since epoch + `TemporalMetadata` | browser at ingestion (`µs = ns / 1000`) |
| SyncFleet ops | ISO-8601 string in payload + µs int field | PyTerrainMap bridge |
| PyRoboStudio UI | shared TimeBus nanoseconds | browser |

Recording clock (implemented): MCAP log/publish time =
`epoch_anchor_ns + round(sim_time_s * 1e9)`. The anchor is the manifest's
optional `start_time_utc` (ISO-8601 with zone; excluded from the manifest
hash) or, when unset, the wall clock at recorder start. The
`/roboreco/session` message carries `clock = {epoch_anchor_ns, source,
log_time}`; PyRoboFrames copies it to `meta/info.json.recording_clock`
(`observation.timestamp_ns` stays sim time), pyroboreplay anchors mission
UTC timestamps on it, and PyRoboVision tracks exports use the same wall ns.
Set `start_time_utc` for byte-identical recordings.

Rules: sim time is authoritative inside simulation; every emitted timestamp
carries an explicit unit suffix in its field name (`_s`, `_ms`, `_us`, `_ns`);
no wall-clock inside physics; wall time only in producer/app provenance.

## 3. Sensor Contract — `sensors-v1`

Reuse `SensorData` field shapes (rgb b64-JPEG, depth f32, LiDAR xyz list,
thermal f32) already defined in `frame_streaming.py`, upgraded with the
metadata the MuJoCo backend already has internally:

```jsonc
{ "sensor_id": "cam0", "sensor_type": "rgb|depth|lidar|thermal|imu|gps",
  "robot_id": "ent:...", "sim_time_s": f64, "seq": u64,
  "frame_id": "robot/base/camera_front",         // TF-like slash path
  "calibration": {                                // emitted per session, by ref
    "calibration_id": "string",
    "intrinsics": { "fx": f64, "fy": f64, "cx": f64, "cy": f64,
                    "width": 640, "height": 480 },   // rgb/depth/thermal
    "extrinsics": { "xyzw_quat": [...], "t": [x,y,z],
                    "parent_frame": "robot/base" },  // sensor pose
    "noise": { "model": "string", "params": { } }
  },
  "data": { /* exact existing SensorData payload shape per type */ },
  "ground_truth_associations": [ { "entity_id": "ent:...", "bbox2d": null |
      [xmin,ymin,xmax,ymax], "position3d_frame": ["world", [x,y,z]] } ]
}
```

- Calibration block is emitted once per session per sensor and referenced by
  `calibration_id` thereafter.
- IMU payload: `[linear_acceleration m/s², angular_velocity rad/s,
  quaternion_xyzw, covariances]` — matches the MuJoCo backend's existing
  computation and pyroboreplay's `Imu` parser.
- GPS payload: `{lat, lon, altitude, covariance_diag, fix_type}` derived from
  manifest `geo_origin` + world pose (new generator; see PLAN Task 2.8).

## 4. Spatial Contract — convention

- Sim world frame: meters, z-up, `world_bounds` as in the existing engine.
- World frame = **ENU frame** with origin = manifest `geo_origin: {lat, lon,
  altitude}` (WGS84). Any geodetic/H3 conversion uses PyTerrainMap's existing
  ENU↔geodetic math (`python/pyterrain_map/ros/coordinate_frames.py`) — the
  terrain adapter is the only place where conversion runs.
- H3 default resolution 9, elevation bucket 1 m (existing constants).
- Every spatial payload declares `"frame": "world"`; robot-local frames use
  `robot/{base|<sensor>}` paths. No frame ambiguity silently allowed.

## 5. Provenance Contract — `provenance-v1`

Single envelope, embedded (required) in: MCAP session channel, LeRobot
`meta/info.json.dataset_provenance_sync`, PyTerrainMap `Observation.metadata.`,
SyncFleet op payload, PyRoboVision eval reports.

```jsonc
{ "schema_version": "provenance-v1",
  "scenario_id": "...", "scenario_version": "1", "world_id": "...",
  "seed": u64, "data_origin": "simulation|real_world",
  "producer": { "repo": "pyrobosimulator", "version": "0.12.6",
                "git_commit": "..." },
  "sim_config": { "timestep_s": 0.002, "physics": "mujoco-3.x",
                  "profile_sha256": "..." },   // manifest hash
  "robot_id": null, "sensor_id": null,           // filled per observation
  "model_version": null,                          // detector version when set
  "observation_ts_us": i64, "confidence": f32 }
```

## 6. MCAP recording profile — `roboreco-v1`

To avoid inventing formats the estate cannot read, recordings use the *same
MCAP approach pyroboreplay and PyRoboFrames already consume*, plus JSON
channels (mcap JSON encoding is already supported by PyRoboFrames'
`mcap.rs` and the sidecar's `mcap` crate):

| Channel | Schema | Notes |
|---|---|---|
| `/roboreco/session` | provenance-v1 + `clock` | once, stamped at the first data frame |
| `/roboreco/world/state` | worldstate-v1 | per step |
| `/roboreco/sensors/{name}` | sensors-v1 | per sensor tick |
| `/roboreco/gt/{robot}` | worldstate subset | ground truth poses |
| `/events` | pyroboreplay.Event-compatible `{event_type, robot_id, sensor_type}` | so the existing replay pipeline reads recordings |

Consumers verified today: PyRoboFrames `convert_mcap` / `RS2` JSON topics;
PyRoboStudio `mcap` crate; pyroboreplay session CLI.

## 7. Architecture diagram (logical flows, communication = files + local HTTP only)

```
pyrobosimulator (MuJoCo, manifest-driven, records roboreco-v1 MCAP)
   │ (files: MCAP, manifest.json, calibration.json)
   ├─→ PyRoboFrames  — MCAP→LeRobot converter, GT features, provenance meta
   ├─→ PyRoboVision  — GT channel eval + record/perturbation harness (file in/out)
   ├─→ PyTerrainMap  — env change events → H3 observations (via ROS bridge shape)
   ├─→ pyroboreplay  — replay/forensics, sim-vs-mission diff (analyzeronto file)
   └─→ PyRoboStudio sidecar (reads recordings + live session WS/SSE)
PyTerrainMap ←→ SyncFleet   (signed ops on `terrain_obs` dataset; JSON+v1 schema)
PyRoboStudio  → sidecar adapters: replay/MCAP, terrain HTTP (live+fixture),
                syncfleet journal, vision eval reports, sim live stream
```

Hard rules carried from the master prompt (entity ownership):
physics truth in simulator; observations from sensor pipeline; predictions in
PyRoboVision; persistent spatial truth in PyTerrainMap; history in replay;
distribution in SyncFleet; presentation in PyRoboStudio. Generated imagery may
only flow as *rendering/testing input*; it never rewrites world state.

## 8. Ownership boundaries for implementation phases

| Repo | Receives from ecosystem | May NOT do |
|---|---|---|
| pyrobosimulator | manifest schemas from PyRoboFrames nt-v3 | render, ingest detections |
| PyRoboFrames | MCAP recordings | simulate, decorate GT itself |
| PyRoboVision | GT + records | produce authoritative env state |
| PyTerrainMap | env events | change sim terrain (record-only) |
| pyroboreplay | recordings | live fleet bookkeeping |
| SyncFleet | ops from bridges | high-rate sensor streams |
| PyRoboStudio | sidecar contracts | physics, processing |
