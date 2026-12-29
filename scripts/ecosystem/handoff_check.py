#!/usr/bin/env python3
"""Cross-repo hand-off check for the robotics stack.

Runs every producer -> consumer hand-off with *real* artifacts, each step in
its own repo's virtualenv (the repos share no runtime dependency):

  sim       pyrobosimulator writes roboreco-v1 recordings (2 robots, slow
            cameras, obstacle-first; and a state-only run)
  frames    PyRoboFrames converts both recordings to LeRobot datasets
  replay    pyroboreplay ingests both; GT-vs-perception with a perfect detector
  vision    PyRoboVision opens the dataset's ground truth, scores a perfect
            tracker per camera, builds an eval-report-v1 from the dataset's
            provenance, and exports tracks
  terrain   PyTerrainMap maps the robot's path and what the tracks saw, sends
            it to SyncFleet (real binary) with sim provenance, and exports
            terrain regions
  studio    the PyRoboStudio sidecar serves all of the above at once: nothing
            comes from its sample data, and all clocks agree

Usage::

    python3 PyRoboStudio/scripts/ecosystem/handoff_check.py [--projects DIR]
        [--keep WORKDIR] [--refresh-fixtures]

``--refresh-fixtures`` copies the freshly generated recordings into each
consumer's test fixture directory. Exit status is non-zero if any hand-off
fails. Requires each repo's ``.venv`` and a built ``SyncFleet`` binary
(``cargo build --release`` in SyncFleet); missing pieces are reported as SKIP.
The repos are expected side by side under one directory (``--projects``).
Contracts: ``docs/architecture/ecosystem/PHASE1_ARCHITECTURE.md``.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

HERE = Path(__file__).resolve()
DEFAULT_PROJECTS = HERE.parents[3]  # <Projects>/PyRoboStudio/scripts/ecosystem/

REPOS = {
    "sim": "PyRoboSimulator/backend",
    "frames": "PyRoboFrames",
    "replay": "PyRoboReplay",
    "vision": "PyRoboVision",
    "terrain": "PyTerrainMap",
    "studio": "PyRoboStudio/sidecar",
}
FIXTURE_DIRS = (
    "PyRoboFrames/tests/fixtures/roboreco",
    "PyRoboReplay/tests/fixtures/roboreco",
    "PyRoboStudio/sidecar/src/pyrobostudio_sidecar/fixtures/roboreco",
)

SNIPPETS = {
    "frames": r'''
import json, sys
from pyroboframes.roboreco import convert_roboreco_mcap
work = sys.argv[1]; out = {}
for name in ("handoff_two_robots", "handoff_state_only"):
    ds = f"{work}/ds_{name}"
    r = convert_roboreco_mcap(f"{work}/{name}.mcap", ds, images_as_video=False)
    out[name] = {k: r[k] for k in ("frames", "robot", "features")}
info = json.load(open(f"{work}/ds_handoff_two_robots/meta/info.json"))
cams = [f for f in out["handoff_two_robots"]["features"] if f.startswith("observation.images.")]
assert out["handoff_two_robots"]["robot"] == "robot_1", out["handoff_two_robots"]["robot"]
assert len(cams) == 2, cams
assert out["handoff_state_only"]["frames"] == 20
assert info["fps"] == 500.0 and info.get("robot_type"), info
print(f"2 datasets; cameras={cams}; fps={info['fps']}")
''',
    "replay": r'''
import sys
from pyroboreplay.ecosystem import load_ecosystem_session
from pyroboreplay.gap_compare import compare_sim_recorded
work = sys.argv[1]; rec = f"{work}/handoff_two_robots.mcap"
s = load_ecosystem_session(rec)
assert s.primary_robot() == "robot_1", s.primary_robot()
assert s.manifest_hash == s.provenance["sim_config"]["profile_sha256"]
assert s.cameras == ["robot_1/rgb_front", "robot_2/rgb_front"], s.cameras
s.mission()
so = load_ecosystem_session(f"{work}/handoff_state_only.mcap")
assert so.primary_robot() == "robot_1"
dets = [{"sim_time_s": b["sim_time_s"], "class_name": "target_box", "bbox2d": box}
        for b in s.gt_tracks["target_box"] for box in b["bbox2d"].values() if box]
gvp = compare_sim_recorded(rec, rec, detections=dets)["gt_vs_perception"]
assert gvp["analysis"] is not None, gvp
print(f"primary=robot_1; manifest hash matches sim; GT boxes={gvp['gt_frames_with_bbox']} analysed")
''',
    "vision": r'''
import sys
from pyrobovision import TracksExport
from pyrobovision.eval.mot_metrics import evaluate
from pyrobovision.eval.report import build_eval_report, to_json
from pyrobovision.integrations.roboframes_dataset import GroundTruthDataset
from pyrobovision.tracking.mot import MOTTracker
work = sys.argv[1]
gt = GroundTruthDataset.open(f"{work}/ds_handoff_two_robots")
assert len(gt.cameras) == 2, gt.cameras
scores = {}
for camera in gt.cameras:
    truth = gt.tracklets(camera)
    scores[camera] = m = evaluate(truth, truth)
    assert m["recall"] == 1.0 and m["precision"] == 1.0, (camera, m)
report = build_eval_report(gt.provenance, gt.scenario(), {"mot": scores}, [])
assert report["provenance"]["producer"]["repo"] == "pyrobosimulator"
open(f"{work}/eval_report.json", "w").write(to_json(report))
tracker = MOTTracker()
export = TracksExport(clip_id=gt.provenance["scenario_id"], max_age=tracker.max_age)
for i, wall_ns in enumerate(gt.wall_timestamps_ns):
    tracker.update(gt.detections(i, gt.cameras[0]))
    export.add_frame(tracker, timestamp_ns=int(wall_ns))
export.write(f"{work}/tracks.json")
print(f"perfect score in {len(scores)} cameras; report + {len(gt)}-frame tracks export written")
''',
    "terrain": r'''
import json, sqlite3, subprocess, sys, pathlib
from pyterrain_map import (Observation, TerrainMap, export_regions,
                          observations_from_dataset, observations_from_tracks)
from pyterrain_map.ros.adapters.base import add_provenance_v1
from pyterrain_map.syncfleet import SyncFleetBridge, observation_entity_id
work, binary = pathlib.Path(sys.argv[1]), sys.argv[2]
prov = json.load(open(work / "session_provenance.json"))
base = dict(robot_id="robot_1", timestamp=1_000_002_000, lat=52.0, lon=13.0,
            sensor_type="pothole", value_json='{"depth_m": 0.08}', confidence=0.9)
sim = Observation(**base); add_provenance_v1(sim, prov)
real = dict(base, metadata={"origin": "real_world"})
assert observation_entity_id(sim) != observation_entity_id(real)
node = work / "syncfleet"; (node / "data").mkdir(parents=True)
cfg = node / "c.toml"
cfg.write_text(f'[node]\nnode_name="handoff"\ndata_dir="{node / "data"}"\nlog_level="warn"\n[storage]\nwal_mode=true\n')
subprocess.run([binary, "init", "--node", "handoff", "--config", str(cfg)], check=True, capture_output=True)
SyncFleetBridge(binary=binary, config=cfg).apply_observations([sim, real])
# the world of this scenario has no GPS: say where its origin is
ds, origin = work / "ds_handoff_two_robots", (52.0, 13.0)
path = observations_from_dataset(ds, origin=origin, every_s=0.01)
seen = observations_from_tracks(work / "tracks.json", ds, origin=origin)
assert path and seen, (len(path), len(seen))
assert {o.robot_id for o in path + seen} == {"robot_1"}, {o.robot_id for o in path + seen}
assert {o.get_metadata()["origin"] for o in path + seen} == {"simulation"}
SyncFleetBridge(binary=binary, config=cfg).apply_observations(path[:1] + seen[:1])
terrain = TerrainMap(); terrain.push_batch([sim, Observation(**real), *path, *seen])
regions = export_regions(terrain, work / "regions.json")["regions"]
rows = [json.loads(p) for (p,) in sqlite3.connect(node / "data" / "syncfleet.db").execute("select payload from operation_journal")]
origins = {r.get("data_origin") for r in rows}
assert origins == {"simulation", "real_world"}, origins
assert any(r.get("provenance", {}).get("scenario_id") == prov["scenario_id"] for r in rows)
print(f"path={len(path)} seen={len(seen)} -> {len(regions)} regions; {len(rows)} journal ops keep provenance")
''',
    "studio": r'''
import sys; from pathlib import Path
from fastapi.testclient import TestClient
from pyrobostudio_sidecar.server import create_app
from pyrobostudio_sidecar.workspace import Workspace
work = Path(sys.argv[1])
fleet = work / "syncfleet" / "data" / "syncfleet.db"
regions = work / "regions.json"
files = dict(recording=work / "handoff_two_robots.mcap", dataset=work / "ds_handoff_two_robots",
             tracks=work / "tracks.json", eval_report=work / "eval_report.json")
if regions.exists():
    files.update(syncfleet=fleet, terrain=regions)
client = TestClient(create_app(ws_port=None, workspace=Workspace(**files)))
def get(path):
    r = client.get(path); assert r.status_code == 200, (path, r.status_code, r.text[:200]); return r.json()
caps = get("/capabilities")
assert caps["sampleData"] is False and caps["origin"] == "simulated", caps
(session,) = get("/sessions")
assert session["provenance"]["scenario_id"] == "handoff-fixture" and session["eventCount"] > 0
types = {t["name"]: t["msgType"] for t in get("/graph")["topics"]}
assert types["/roboreco/world/state"] == "worldstate", types
assert {"robot_1", "robot_2"} <= {f["frameId"] for f in get("/tf")["frames"]}
dataset = get("/repos/lerobot/summary")
assert dataset["provenance"]["dataset_provenance_sync"]["scenario_id"] == "handoff-fixture"
assert get("/repos/lerobot/episodes/0/steps")
assert get("/repos/eval-report")["scenario"]["scenario_id"] == "handoff-fixture"
frames = get("/repos/vision-tracks/frames")
assert len(frames) == dataset["total_frames"], (len(frames), dataset["total_frames"])
# one clock: recording span == dataset rows == tracks export timestamps
span = session["span"]
assert (frames[0]["timestampNs"], frames[-1]["timestampNs"]) == (span["startNs"], span["endNs"]), span
fleet_text = "terrain and fleet skipped"
if regions.exists():
    cells = get("/terrain/regions")
    assert {c["sourceRobot"] for c in cells} == {"robot_1"}, cells
    st = get("/repos/syncfleet/status")
    assert st["journal"]["operations"] == 4, st
    fleet_text = f"{len(cells)} terrain regions; {st['journal']['operations']} fleet operations"
print(f"{len(frames)} frames on one clock; {session['eventCount']} events; {fleet_text}")
''',
    "session_provenance": r'''
import json, sys
from mcap.reader import make_reader
work = sys.argv[1]
with open(f"{work}/handoff_two_robots.mcap", "rb") as fh:
    for _s, _c, m in make_reader(fh).iter_messages(topics=["/roboreco/session"]):
        json.dump(json.loads(m.data)["provenance"], open(f"{work}/session_provenance.json", "w"))
        break
print("ok")
''',
}


def _python(projects: Path, key: str) -> Path | None:
    p = projects / REPOS[key] / ".venv" / "bin" / "python"
    return p if p.exists() else None


def _run(py: Path, code: str, *args: str, cwd: Path) -> tuple[bool, str]:
    proc = subprocess.run(
        [str(py), "-I", "-c", textwrap.dedent(code), *args],
        capture_output=True, text=True, cwd=str(cwd), timeout=600,
    )
    out = (proc.stdout.strip().splitlines() or [""])[-1]
    if proc.returncode != 0:
        err = [ln for ln in proc.stderr.strip().splitlines() if ln.strip()]
        return False, (err[-1] if err else out)
    return True, out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--projects", type=Path, default=DEFAULT_PROJECTS)
    ap.add_argument("--keep", type=Path, help="empty directory to keep artifacts in")
    ap.add_argument("--refresh-fixtures", action="store_true")
    args = ap.parse_args()
    projects = args.projects.resolve()
    work = args.keep.resolve() if args.keep else Path(tempfile.mkdtemp(prefix="handoff-"))
    work.mkdir(parents=True, exist_ok=True)

    if any(work.iterdir()):
        ap.error(f"{work} is not empty: an old run's files could pass for new ones")

    results: list[tuple[str, str, str]] = []

    def step(name: str, key: str, code: str, *extra: str) -> bool:
        py = _python(projects, key)
        if py is None:
            results.append((name, "SKIP", f"no venv at {REPOS[key]}/.venv"))
            return False
        ok, msg = _run(py, code, str(work), *extra, cwd=work)
        results.append((name, "PASS" if ok else "FAIL", msg))
        return ok

    sim_py = _python(projects, "sim")
    if sim_py is None:
        print("SKIP: simulator venv missing; nothing to hand off")
        return 1
    gen = projects / "PyRoboSimulator" / "examples" / "make_handoff_fixtures.py"
    proc = subprocess.run([str(sim_py), str(gen), str(work)], capture_output=True, text=True,
                          cwd=str(gen.parents[1] / "backend"), timeout=600)
    results.append(("sim -> recordings", "PASS" if proc.returncode == 0 else "FAIL",
                    (proc.stdout or proc.stderr).strip().splitlines()[-1] if (proc.stdout or proc.stderr) else ""))
    if proc.returncode != 0:
        _report(results, work)
        return 1
    _run(sim_py, SNIPPETS["session_provenance"], str(work), cwd=work)

    if args.refresh_fixtures:
        for d in FIXTURE_DIRS:
            dest = projects / d
            dest.mkdir(parents=True, exist_ok=True)
            for f in ("handoff_two_robots.mcap", "handoff_state_only.mcap"):
                shutil.copy2(work / f, dest / f)
        results.append(("refresh fixtures", "PASS", f"copied into {len(FIXTURE_DIRS)} repos"))

    frames_ok = step("sim -> PyRoboFrames", "frames", SNIPPETS["frames"])
    step("sim -> pyroboreplay", "replay", SNIPPETS["replay"])
    vision_ok = frames_ok and step("PyRoboFrames -> PyRoboVision", "vision", SNIPPETS["vision"])
    if vision_ok:
        binary = projects / "SyncFleet" / "target" / "release" / "syncfleet"
        if binary.exists():
            step("PyRoboFrames + PyRoboVision -> PyTerrainMap -> SyncFleet", "terrain", SNIPPETS["terrain"], str(binary))
        else:
            results.append(("PyTerrainMap -> SyncFleet", "SKIP", "build SyncFleet: cargo build --release"))
        step("all of it -> PyRoboStudio", "studio", SNIPPETS["studio"])
    else:
        results.append(("PyRoboVision -> downstream", "SKIP", "an earlier step failed"))

    return _report(results, work)


def _report(results, work: Path) -> int:
    width = max(len(n) for n, _, _ in results)
    for name, status, msg in results:
        print(f"{status:4}  {name:<{width}}  {msg}")
    print(f"artifacts: {work}")
    return 1 if any(s == "FAIL" for _, s, _ in results) else 0


if __name__ == "__main__":
    sys.exit(main())
