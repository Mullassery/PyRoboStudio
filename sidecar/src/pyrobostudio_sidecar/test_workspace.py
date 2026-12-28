"""The sidecar on files of your own instead of the packaged samples."""
import json
import shutil
import sqlite3

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient

from pyrobostudio_sidecar import syncfleet
from pyrobostudio_sidecar.lerobot import LeRobotAdapter
from pyrobostudio_sidecar.mission import sha256_of
from pyrobostudio_sidecar.paths import FIXTURES
from pyrobostudio_sidecar.server import create_app
from pyrobostudio_sidecar.test_lerobot import write_minimal_dataset
from pyrobostudio_sidecar.workspace import Workspace, WorkspaceError

RECORDING = FIXTURES / "roboreco" / "handoff_two_robots.mcap"


def serve(**files) -> TestClient:
    return TestClient(create_app(ws_port=None, workspace=Workspace(**files)))


def test_recording_is_served_instead_of_the_sample():
    client = serve(recording=RECORDING)
    caps = client.get("/capabilities").json()
    assert caps["sampleData"] is False
    assert caps["origin"] == "simulated"
    (session,) = client.get("/sessions").json()
    assert session["id"] == "handoff_two_robots"
    assert session["provenance"]["scenario_id"] == "handoff-fixture"

    events = client.get("/sessions/handoff_two_robots/events").json()
    assert len(events) == session["eventCount"] > 0
    assert events[0]["label"] == "entity added: target_box"
    assert session["span"]["startNs"] <= events[0]["timestampNs"] <= session["span"]["endNs"]

    graph = client.get("/graph").json()
    assert graph["nodes"] == graph["edges"] == []
    assert {t["name"] for t in graph["topics"]} >= {"/roboreco/world/state", "/events"}
    assert all(a["hz"] > 0 for a in graph["activity"])

    frames = {f["frameId"]: f for f in client.get("/tf").json()["frames"]}
    assert set(frames) == {"world", "target_box", "robot_1", "robot_2"}
    assert frames["robot_1"]["parentId"] == "world"
    assert frames["target_box"]["translation"] == [7.0, 5.0, 0.3]


def test_max_limits_the_samples():
    client = serve(recording=RECORDING)
    url = "/topics/t/roboreco/world/state/samples"
    assert len(client.get(url, params={"max": 3}).json()) == 3
    assert len(client.get(url, params={"max": 15}).json()) == 15
    assert client.get(url, params={"max": 0}).status_code == 422


def test_sample_data_never_fills_the_gaps():
    client = serve(recording=RECORDING)
    assert client.get("/terrain/regions").json() == []
    assert client.get("/missions").json() == []
    assert client.get("/repos/lerobot/summary").status_code == 503
    assert not any(a["loaded"] for a in client.get("/repos").json()["adapters"])
    without_recording = serve(tracks=FIXTURES / "sample_tracks.json")
    assert without_recording.get("/sessions").json() == []
    assert without_recording.get("/graph").json()["topics"] == []
    assert without_recording.get("/repos/vision-tracks/summary").json()["frames"] > 0


def test_terrain_and_eval_report(tmp_path):
    region = {
        "cellId": "8c2a1072b59d1ff", "confidence": 0.8, "ageNs": 5, "sourceRobot": "r1",
        "conflict": False, "centroid": [-74.0, 40.7],
    }
    terrain = tmp_path / "regions.json"
    terrain.write_text(json.dumps({"schema_version": "terrain-regions-v1", "regions": [region]}))
    report = tmp_path / "report.json"
    report.write_text(json.dumps({"schema_version": "eval-report-v1", "metrics": {"mota": 0.5}}))
    client = serve(terrain=terrain, eval_report=report)
    assert client.get("/terrain/regions").json() == [region]
    assert client.get("/repos/eval-report").json()["metrics"] == {"mota": 0.5}


@pytest.mark.parametrize("option", ["recording", "dataset", "tracks", "terrain", "eval_report", "syncfleet"])
def test_a_file_that_cannot_be_read_stops_the_start(tmp_path, option):
    bad = tmp_path / "bad"
    with pytest.raises(WorkspaceError, match="no such file"):
        serve(**{option: bad})
    bad.write_text("{}")
    with pytest.raises(ValueError):
        serve(**{option: bad})


def test_steps_of_an_episode_in_a_later_file(tmp_path):
    root = tmp_path / "ds"
    write_minimal_dataset(root, 10, [[[0.0, 1.0], [1.0, 2.0]], [[5.0, 6.0], [7.0, 8.0]]])
    # split the second episode into a data file of its own
    data = root / "data" / "chunk-000"
    table = pq.read_table(data / "file-000.parquet")
    pq.write_table(table.slice(0, 2), data / "file-000.parquet")
    pq.write_table(table.slice(2, 2), data / "file-001.parquet")
    meta = root / "meta" / "episodes" / "chunk-000" / "file-000.parquet"
    episodes = pq.read_table(meta)
    column = episodes.column_names.index("data/file_index")
    pq.write_table(episodes.set_column(column, "data/file_index", pa.array([0, 1])), meta)

    first, second = (LeRobotAdapter(root).steps(i) for i in (0, 1))
    assert [s["globalStep"] for s in second] == [2, 3]
    name = next(k for k, v in second[0]["features"].items() if v == [5.0, 6.0])
    assert first[0]["features"][name] == [0.0, 1.0]


def test_images_are_named_not_sent(tmp_path):
    root = tmp_path / "ds"
    write_minimal_dataset(root, 10, [[[0.0, 1.0]]])
    data = root / "data" / "chunk-000" / "file-000.parquet"
    pq.write_table(pq.read_table(data).append_column("observation.depth.front", pa.array([[1.0] * 400])), data)
    info = json.loads((root / "meta" / "info.json").read_text())
    info["features"]["observation.depth.front"] = {"dtype": "float32", "shape": [20, 20]}
    (root / "meta" / "info.json").write_text(json.dumps(info))
    (step,) = LeRobotAdapter(root).steps(0)
    assert step["omitted"] == ["observation.depth.front"]
    assert "observation.depth.front" not in step["features"]
    assert [0.0, 1.0] in step["features"].values()


def test_syncfleet_reads_a_running_nodes_newest_operations(tmp_path):
    db = tmp_path / "node one.db"
    shutil.copy(FIXTURES / "syncfleet.db", db)
    writer = sqlite3.connect(db)
    writer.execute("PRAGMA journal_mode=WAL")
    before = writer.execute("SELECT COUNT(*) FROM operation_journal").fetchone()[0]
    writer.execute("INSERT INTO operation_journal (dataset_id, origin_seq, created_at) VALUES (1, 99, '2026-12-01')")
    writer.commit()  # stays in the write-ahead log while the writer is open
    reader = syncfleet.open_ro(db)
    assert syncfleet.status(reader)["journal"]["operations"] == before + 1
    reader.close()
    writer.close()


def test_folder_hash_follows_names_and_content(tmp_path):
    (tmp_path / "a").write_text("1")
    first = sha256_of(tmp_path)
    (tmp_path / "a").write_text("2")
    second = sha256_of(tmp_path)
    (tmp_path / "a").rename(tmp_path / "b")
    assert len({first, second, sha256_of(tmp_path)}) == 3


def test_websocket_repeats_your_recording():
    import foxglove

    from pyrobostudio_sidecar.ws_transport import WsTransport

    seen = []
    log = foxglove.log
    transport = WsTransport(RECORDING, port=9893, play=True)
    foxglove.log = lambda topic, payload, log_time: seen.append((topic, log_time))
    try:
        transport.start()
        deadline = 100
        while [t for t, _ in seen].count("/roboreco/session") < 2 and deadline:
            transport._stopping.wait(0.1)
            deadline -= 1
    finally:
        transport.stop()
        foxglove.log = log
    assert [t for t, _ in seen].count("/roboreco/session") >= 2
    assert transport._player is None
