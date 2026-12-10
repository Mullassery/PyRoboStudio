#!/usr/bin/env python3
"""Cross-repo hand-off check for the robotics stack.

Runs every producer -> consumer hand-off with *real* artifacts, each step in
its own repo's virtualenv (the repos share no runtime dependency):

  sim       pyrobosimulator writes roboreco-v1 recordings (2 robots, slow
            cameras, obstacle-first; and a state-only run)
  frames    PyRoboFrames converts both recordings to LeRobot datasets
  replay    pyroboreplay ingests both; GT-vs-perception with a perfect detector
  vision    PyRoboVision scores PyRoboFrames' GT arrays as-is (NaN = hidden),
            builds an eval-report-v1 from the dataset's provenance, and
            exports tracks for Studio's track debugger
  studio    PyRoboStudio opens the recording, the PyRoboFrames dataset and the
            PyRoboVision tracks export; all three agree on the clock
  terrain   PyTerrainMap -> SyncFleet (real binary) with sim provenance
  fleet     PyRoboStudio reads the resulting SyncFleet journal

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
import json, sys, numpy as np, pyarrow.parquet as pq
from pyroboframes.roboreco import convert_roboreco_mcap
work = sys.argv[1]; out = {}
for name in ("handoff_two_robots", "handoff_state_only"):
    ds = f"{work}/ds_{name}"
    r = convert_roboreco_mcap(f"{work}/{name}.mcap", ds, images_as_video=False)
    out[name] = {k: r[k] for k in ("frames", "robot", "features")}
t = pq.read_table(f"{work}/ds_handoff_two_robots/data/chunk-000/file-000.parquet")
gt = {c: np.asarray(t.column(c).to_pylist(), float) for c in t.column_names if c.startswith("annotations.gt.")}
np.savez(f"{work}/gt.npz", **gt)
info = json.load(open(f"{work}/ds_handoff_two_robots/meta/info.json"))
json.dump(info["dataset_provenance_sync"], open(f"{work}/provenance.json", "w"))
anchor = info["recording_clock"]["epoch_anchor_ns"]
ts = np.asarray(t.column("observation.timestamp_ns").to_pylist()).ravel()
np.save(f"{work}/wall_ns.npy", anchor + ts)
cams = [f for f in out["handoff_two_robots"]["features"] if f.startswith("observation.images.")]
assert out["handoff_two_robots"]["robot"] == "robot_1", out["handoff_two_robots"]["robot"]
assert len(cams) == 2, cams
assert out["handoff_state_only"]["frames"] == 20
assert info["fps"] == 500.0 and info.get("robot_type"), info
print(f"2 datasets; cameras={cams}; gt columns={len(gt)}; fps={info['fps']}")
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
import json, sys, numpy as np
from pyrobovision.eval.mot_metrics import Tracklet, evaluate
from pyrobovision.eval.report import build_eval_report
work = sys.argv[1]
z = np.load(f"{work}/gt.npz"); cols = list(z.files)
gt = [Tracklet(c, {i: z[c][i] for i in range(len(z[c]))}) for c in cols]  # NaN rows as-is
pred = [Tracklet("p" + c, {i: z[c][i] for i in range(len(z[c])) if not np.isnan(z[c][i]).any()}) for c in cols]
m = evaluate(gt, pred)
assert m["recall"] == 1.0 and m["precision"] == 1.0, m
prov = json.load(open(f"{work}/provenance.json"))
rep = build_eval_report(prov, {"scenario_id": prov["scenario_id"]}, {"mot": m}, [])
assert rep["provenance"]["producer"]["repo"] == "pyrobosimulator"
from pyrobovision import TracksExport
from pyrobovision.tracking.mot import Detection, MOTTracker
wall = np.load(f"{work}/wall_ns.npy"); tracker = MOTTracker()
export = TracksExport(clip_id=prov["scenario_id"], max_age=tracker.max_age)
for i in range(len(wall)):
    tracker.update([Detection(bbox=z[c][i], confidence=1.0) for c in cols if not np.isnan(z[c][i]).any()])
    export.add_frame(tracker, timestamp_ns=int(wall[i]))
export.write(f"{work}/tracks.json")
print(f"perfect tracker on PyRoboFrames GT: recall={m['recall']} precision={m['precision']}; report + tracks export OK")
''',
    "studio": r'''
import sys; from pathlib import Path
from pyrobostudio_sidecar import recorded
from pyrobostudio_sidecar.lerobot import LeRobotAdapter
work = Path(sys.argv[1])
s = recorded.load_session(work / "handoff_two_robots.mcap", "x")
assert s.span()["startNs"] > 0
types = {t["name"]: t["msgType"] for t in s.topics}
assert types["/roboreco/world/state"] == "worldstate", types
a = LeRobotAdapter(work / "ds_handoff_two_robots")
assert a.provenance()["dataset_provenance_sync"]["scenario_id"] == "handoff-fixture"
a.steps(0, 2)
from pyrobostudio_sidecar import vision_tracks
tr = vision_tracks.load_tracks(work / "tracks.json")
summary = vision_tracks.summarize(tr)
assert summary["frames"] == a.summary()["total_frames"], summary
# one clock: recording span == dataset rows == tracks export timestamps
first, last = tr["frames"][0]["timestampNs"], tr["frames"][-1]["timestampNs"]
assert (first, last) == (s.span()["startNs"], s.span()["endNs"]), (first, last, s.span())
print(f"recording topics={len(s.topics)}; dataset frames={a.summary()['total_frames']}; "
      f"tracks={summary['totalTrackInstances']}; clocks agree")
''',
    "terrain": r'''
import json, sqlite3, subprocess, sys, pathlib
from pyterrain_map import Observation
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
rows = [json.loads(p) for (p,) in sqlite3.connect(node / "data" / "syncfleet.db").execute("select payload from operation_journal")]
origins = {r.get("data_origin") for r in rows}
assert origins == {"simulation", "real_world"}, origins
assert any(r.get("provenance", {}).get("scenario_id") == prov["scenario_id"] for r in rows)
print(f"{len(rows)} journal ops; sim provenance kept; sim/real ids distinct")
''',
    "fleet": r'''
import sys
from pyrobostudio_sidecar import syncfleet
st = syncfleet.status(syncfleet.open_ro(sys.argv[1] + "/syncfleet/data/syncfleet.db"))
assert st["journal"]["operations"] == 2, st
print(f"fleet panel: {st['journal']['operations']} ops in dataset {st['journal']['datasets'][0]['datasetId']}")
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
    ap.add_argument("--keep", type=Path, help="work directory to keep artifacts in")
    ap.add_argument("--refresh-fixtures", action="store_true")
    args = ap.parse_args()
    projects = args.projects.resolve()
    work = args.keep.resolve() if args.keep else Path(tempfile.mkdtemp(prefix="handoff-"))
    work.mkdir(parents=True, exist_ok=True)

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
    if frames_ok:
        step("PyRoboFrames -> PyRoboVision", "vision", SNIPPETS["vision"])
        step("sim + PyRoboFrames + PyRoboVision -> Studio", "studio", SNIPPETS["studio"])
    else:
        results.append(("PyRoboFrames -> downstream", "SKIP", "PyRoboFrames step failed"))

    binary = projects / "SyncFleet" / "target" / "release" / "syncfleet"
    if binary.exists():
        if step("sim provenance -> PyTerrainMap -> SyncFleet", "terrain", SNIPPETS["terrain"], str(binary)):
            step("SyncFleet journal -> PyRoboStudio", "studio", SNIPPETS["fleet"])
    else:
        results.append(("PyTerrainMap -> SyncFleet", "SKIP", "build SyncFleet: cargo build --release"))

    return _report(results, work)


def _report(results, work: Path) -> int:
    width = max(len(n) for n, _, _ in results)
    for name, status, msg in results:
        print(f"{status:4}  {name:<{width}}  {msg}")
    print(f"artifacts: {work}")
    return 1 if any(s == "FAIL" for _, s, _ in results) else 0


if __name__ == "__main__":
    sys.exit(main())
