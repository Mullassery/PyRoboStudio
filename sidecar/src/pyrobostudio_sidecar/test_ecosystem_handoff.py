"""Ecosystem hand-off: Studio adapters on what the producers actually write.

- roboreco-v1 MCAP written by the real simulator
  (``fixtures/roboreco/handoff_two_robots.mcap``, from
  ``pyrobosimulator/examples/make_handoff_fixtures.py``);
- LeRobot datasets as PyRoboFrames' roboreco converter writes them
  (provenance in ``meta/info.json``; ``robot_type`` may be absent).
"""
import json
from pathlib import Path

from pyrobostudio_sidecar import recorded
from pyrobostudio_sidecar.lerobot import LeRobotAdapter
from pyrobostudio_sidecar.paths import FIXTURES
from pyrobostudio_sidecar.test_lerobot import write_minimal_dataset

FIXTURE = FIXTURES / "roboreco" / "handoff_two_robots.mcap"

PROV = {
    "schema_version": "provenance-v1",
    "scenario_id": "handoff-fixture",
    "seed": 11,
    "data_origin": "simulation",
    "producer": {"repo": "pyrobosimulator", "version": "0.12.6", "git_commit": None},
}


def test_roboreco_recording_topics_and_span():
    s = recorded.load_session(FIXTURE, "handoff")
    types = {t["name"]: t["msgType"] for t in s.topics}
    assert types["/roboreco/session"] == "provenance"
    assert types["/roboreco/world/state"] == "worldstate"
    assert types["/roboreco/sensors/robot_2/rgb_front"] == "sensors"
    assert all("schemaId" not in t for t in s.topics)
    span = s.span()
    # log times are epoch ns (fixture anchored at 2026-01-01Z); the session
    # block is stamped at the first data frame, so there is no lead-in
    assert span["startNs"] == 1_767_225_600 * 1_000_000_000 + 2_000_000
    assert span["endNs"] - span["startNs"] < 1_000_000_000


def _rewrite_info(root: Path, **changes) -> None:
    p = root / "meta" / "info.json"
    info = json.loads(p.read_text())
    for k, v in changes.items():
        if v is None:
            info.pop(k, None)
        else:
            info[k] = v
    p.write_text(json.dumps(info))


def test_lerobot_without_robot_type_opens(tmp_path):
    root = tmp_path / "ds"
    write_minimal_dataset(root, 10, [[[0.0, 1.0], [1.0, 2.0]]])
    _rewrite_info(root, robot_type=None)
    a = LeRobotAdapter(root)
    assert a.summary()["robot_type"] is None
    assert a.summary()["total_frames"] == 2


def test_lerobot_surfaces_roboreco_provenance(tmp_path):
    root = tmp_path / "ds"
    write_minimal_dataset(root, 10, [[[0.0, 1.0], [1.0, 2.0]]])
    _rewrite_info(root, dataset_provenance_sync=PROV)
    assert LeRobotAdapter(root).provenance()["dataset_provenance_sync"] == PROV
