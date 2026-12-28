"""PyRoboStudio sidecar FastAPI application (offline/recorded mode).

Serves the HTTP control plane (/capabilities, /graph, /topics, /tf,
/sessions, /sessions/{id}/events, /terrain/regions) from the files of a
``Workspace``, or from the packaged sample data (an MCAP fixture plus
deterministic metadata) when it is empty. No ROS install required. Live ROS mode
requires a ROS 2 environment (Ubuntu); this build reports that honestly
via /capabilities.adapterStatus instead of pretending.
"""
import json
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query

from pyrobostudio_sidecar.mission import (
    MissionError,
    load_manifest,
    manifest_out,
    mission_summary,
)
from pyrobostudio_sidecar.paths import FIXTURES
from pyrobostudio_sidecar.recorded import (
    degraded_topics,
    entity_frames,
    iter_samples,
    load_session,
    origin,
    provenance,
    recorded_events,
    topic_activity,
)
from pyrobostudio_sidecar.repos import create_router, missing_reason, mount
from pyrobostudio_sidecar.terrain_fixture import regions_json
from pyrobostudio_sidecar.workspace import Workspace, WorkspaceError, load_terrain
from pyrobostudio_sidecar.ws_transport import WsTransport

DEFAULT_SAMPLES = 10
MAX_SAMPLES = 200
WS_PORT = 9887


def _load_json(name: str) -> object:
    return json.loads((FIXTURES / name).read_text())


def create_app(
    session_id: str | None = None,
    ws_port: int | None = WS_PORT,
    workspace: Workspace | None = None,
) -> FastAPI:
    workspace = workspace or Workspace()
    sample = workspace.is_sample
    mounts = mount(workspace)
    if workspace.terrain:
        load_terrain(workspace.terrain)  # refuse a bad file now, not on the first request
    mcap_path = FIXTURES / "sample_session.mcap" if sample else workspace.recording
    if sample and not mcap_path.exists():
        raise RuntimeError(
            f"fixture missing: {mcap_path} (set PYROBOSTUDIO_FIXTURES or run `python -m pyrobostudio_sidecar.make_fixture`)"
        )
    ws_transport = WsTransport(mcap_path, port=ws_port, play=not sample) if ws_port and mcap_path else None

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if ws_transport:
            ws_transport.start()
        yield
        if ws_transport:
            ws_transport.stop()

    app = FastAPI(lifespan=lifespan)
    app.include_router(create_router(mounts, sample))
    fmcap = None
    if mcap_path:
        try:
            fmcap = load_session(mcap_path, session_id or mcap_path.stem)
        except Exception as e:  # the mcap library raises its own kinds for damaged files
            raise WorkspaceError(f"recording: cannot open {mcap_path}: {e}") from e
    topics = fmcap.topics if fmcap else []
    session_origin = origin(fmcap) if fmcap and not sample else "recorded"
    degraded = [f"{name}: not JSON, content not shown" for name in degraded_topics(fmcap)] if fmcap else []
    degraded.append(
        "graph metadata from fixture, not DDS discovery"
        if sample
        else "topics only: a recording does not say which nodes used them"
    )

    def events() -> list[dict]:
        if fmcap is None:
            return []
        return _load_json("sample_events.json") if sample else recorded_events(fmcap)

    @app.get("/capabilities")
    def capabilities() -> dict:
        ws_state = bool(ws_transport) and (ws_transport.starting or ws_transport.loaded)
        return {
            "schema_version": "1",
            "origin": session_origin,
            "sampleData": sample,
            "sources": {name: str(path) for name, path in workspace.given().items()},
            "rosConnected": False,
            "rosDistro": None,
            "capabilities": sorted(
                [
                    "session.read",
                    "session.playback_control",
                    "graph.read",
                    "topics.read",
                    "tf.read",
                    "terrain.read",
                ]
            ),
            "adapterStatus": [
                {
                    "name": "recorded",
                    "loaded": fmcap is not None,
                    "degraded": degraded if fmcap else [],
                    "errors": [] if fmcap else [missing_reason(sample)],
                },
                {"name": "foxglove-ws", "loaded": ws_state, "errors": [] if ws_state else ["websocket transport not started"]},
                {
                    "name": "ros-live",
                    "loaded": False,
                    "errors": ["no ROS 2 environment on this host"],
                },
                *[
                    {
                        "name": f"repos/{name}",
                        "loaded": m is not None,
                        "degraded": [] if m is None else m.degraded,
                        "errors": [] if m is not None else [missing_reason(sample)],
                    }
                    for name, m in mounts.items()
                ],
            ],
            "limits": {"maxSubscriptions": 8, "maxBufferedMessages": 200},
        }

    @app.get("/graph")
    def graph() -> dict:
        if fmcap is None:
            return {"nodes": [], "topics": [], "edges": [], "activity": []}
        base = _load_json("sample_graph.json") if sample else {
            "nodes": [],
            "topics": [{k: t[k] for k in ("id", "name", "msgType", "pubCount", "subCount")} for t in topics],
            "edges": [],
        }
        activity = topic_activity(fmcap)
        activity_out = []
        for row in activity:
            tid = row["topicId"]
            hz = 1_000_000_000 * row["messageCount"] / max(1, fmcap.end_ns - fmcap.start_ns)
            activity_out.append(
                {"topicId": tid, "hz": round(hz, 2), "reliability": "observed"}
            )
        return {**base, "activity": activity_out}

    @app.get("/topics/{topic_id:path}/samples")
    def topic_samples(
        topic_id: str, max: int = Query(DEFAULT_SAMPLES, ge=1, le=MAX_SAMPLES)
    ) -> list[dict]:
        name = next((t["name"] for t in topics if t["id"] == topic_id), None)
        if name is None:
            raise HTTPException(404, f"unknown topic {topic_id}")
        samples = iter_samples(fmcap, name, max)
        return [
            {
                "topicId": topic_id,
                "seq": i,
                "timestampNs": s.timestamp_ns,
                "payload": s.payload,
            }
            for i, s in enumerate(samples)
        ]

    @app.get("/tf")
    def tf() -> dict:
        if sample:
            return _load_json("sample_tf.json")
        return {"frames": entity_frames(fmcap) if fmcap else []}

    @app.get("/sessions")
    def sessions() -> list[dict]:
        if fmcap is None:
            return []
        return [
            {
                "id": fmcap.session_id,
                "format": "mcap",
                "origin": session_origin,
                "provenance": None if sample else provenance(fmcap),
                "span": fmcap.span(),
                "topicCount": len(topics),
                "eventCount": len(events()),
                "degraded": degraded,
            }
        ]

    @app.get("/sessions/{sid}/events")
    def session_events(sid: str) -> list[dict]:
        if fmcap is None or sid != fmcap.session_id:
            raise HTTPException(404, f"unknown session {sid}")
        return events()

    mission_path = FIXTURES / "mission_warehouse.json" if sample else workspace.mission

    @app.get("/missions")
    def missions() -> list[dict]:
        path = mission_path
        if path is None or not path.exists():
            return []
        try:
            return [mission_summary(load_manifest(path))]
        except MissionError as e:
            return [{"missionId": None, "error": f"manifest invalid: {e}"}]

    @app.get("/missions/{mid}")
    def mission_detail(mid: str) -> dict:
        path = mission_path
        if path is None or not path.exists():
            raise HTTPException(404, f"unknown mission {mid}")
        try:
            data = load_manifest(path)
        except MissionError as e:
            raise HTTPException(500, f"manifest invalid: {e}")
        if data["mission_id"] != mid:
            raise HTTPException(404, f"unknown mission {mid}")
        return manifest_out(data)

    @app.get("/terrain/regions")
    def terrain() -> list[dict]:
        if sample:
            return regions_json()
        return load_terrain(workspace.terrain) if workspace.terrain else []

    return app


app = create_app()

if __name__ == "__main__":
    from pyrobostudio_sidecar import main

    main()
