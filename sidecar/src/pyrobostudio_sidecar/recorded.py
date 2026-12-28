"""Recorded-session adapter: reads MCAP fixtures and derives map data.

No ROS install required. Decodes JSON-encoded messages natively; reports
undecodable topics as `degraded` (never silently skipped), per
docs/architecture/data-source-contracts.md.
"""
import json
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from mcap.reader import make_reader


@dataclass
class RecordedSample:
    topic: str
    timestamp_ns: int
    payload: object


@dataclass
class RecordedSession:
    path: Path
    session_id: str
    topics: list[dict]
    start_ns: int
    end_ns: int
    degraded: list[str]

    def span(self) -> dict:
        return {
            "startNs": self.start_ns,
            "endNs": self.end_ns,
            "clockDomain": "session_ns",
        }


def load_session(mcap_path: Path, session_id: str) -> RecordedSession:
    with open(mcap_path, "rb") as fp:
        reader = make_reader(fp)
        summary = reader.get_summary()
        if summary is None:
            raise ValueError(f"{mcap_path}: not indexed; regenerate the fixture")
        if summary.statistics is None:
            raise ValueError(f"{mcap_path}: has no statistics record")
        by_name: dict[str, dict] = {}
        counts = summary.statistics.channel_message_counts
        for ch in summary.channels.values():
            topic = by_name.setdefault(
                ch.topic,
                # one channel per publisher; a recording does not say who subscribed
                {"id": f"t{ch.topic}", "name": ch.topic, "msgType": "", "pubCount": 0, "subCount": 0,
                 "channelId": ch.id, "schemaId": ch.schema_id, "qm": ch.message_encoding,
                 "messageCount": 0},
            )
            topic["pubCount"] += 1
            topic["messageCount"] += counts.get(ch.id, 0)
        topics = list(by_name.values())
        profiles = {sch.id: sch for sch in summary.schemas.values()}
        for t in topics:
            sch = profiles.get(t.pop("schemaId"))
            if sch:
                t["msgType"] = sch.name
        return RecordedSession(
            path=mcap_path,
            session_id=session_id,
            topics=topics,
            start_ns=summary.statistics.message_start_time,
            end_ns=summary.statistics.message_end_time,
            degraded=[],
        )


def iter_samples(session: RecordedSession, topic_name: str, max_count: int) -> list[RecordedSample]:
    out: list[RecordedSample] = []
    with open(session.path, "rb") as fp:
        for _schema, channel, message in make_reader(fp).iter_messages(topics=[topic_name]):
            try:
                payload = json.loads(message.data)
            except (ValueError, UnicodeDecodeError):
                continue
            out.append(RecordedSample(channel.topic, message.log_time, payload))
            if len(out) >= max_count:
                break
    return out


def topic_activity(session: RecordedSession) -> list[dict]:
    return [
        {
            "topicId": topic["id"],
            "messageCount": topic["messageCount"],
            "encoding": topic["qm"],
            "reliability": "observed",
        }
        for topic in session.topics
    ]


def degraded_topics(session: RecordedSession) -> list[str]:
    """Topics whose first message is not JSON, so that their content cannot be shown."""
    return sorted(
        t["name"] for t in session.topics if t["messageCount"] and not iter_samples(session, t["name"], 1)
    )


# --- roboreco-v1: what PyRoboSimulator records (docs/architecture/ecosystem) ---

MAX_EVENTS = 1000


def _payloads(session: RecordedSession, topic: str, *, reverse: bool = False) -> Iterator[tuple[int, dict]]:
    with open(session.path, "rb") as fp:
        for _schema, _channel, message in make_reader(fp).iter_messages(topics=[topic], reverse=reverse):
            try:
                payload = json.loads(message.data)
            except (ValueError, UnicodeDecodeError):
                continue
            if isinstance(payload, dict):
                yield message.log_time, payload


def provenance(session: RecordedSession) -> dict | None:
    """The recording's ``provenance-v1`` block, if it has one."""
    _, payload = next(_payloads(session, "/roboreco/session"), (0, {}))
    return payload.get("provenance")


def origin(session: RecordedSession) -> str:
    return "simulated" if (provenance(session) or {}).get("data_origin") == "simulation" else "recorded"


def entity_frames(session: RecordedSession) -> list[dict]:
    """Where everything was at the end of the recording, as frames under the world frame."""
    stamp, payload = next(_payloads(session, "/roboreco/world/state", reverse=True), (0, {}))
    state = payload.get("data") or {}
    frames: dict[str, dict] = {}
    for entity in state.get("entities", []):
        pose = entity.get("pose") or {}
        if not pose.get("position"):
            continue
        parent = pose.get("frame") or state.get("frame") or "world"
        frames.setdefault(parent, {"frameId": parent, "authority": session.session_id})
        name = entity.get("name") or entity["entity_id"]
        frames[name] = {
            "frameId": name,
            "parentId": parent,
            "authority": session.session_id,
            "latestNs": stamp,
            "translation": pose["position"],
            "rotation": pose.get("quaternion_xyzw") or [0.0, 0.0, 0.0, 1.0],
        }
    return list(frames.values())


def recorded_events(session: RecordedSession) -> list[dict]:
    """The first 1000 events of the recording. It has no severities, so they are all "info"."""
    _, first = next(_payloads(session, "/roboreco/world/state", reverse=True), (0, {}))
    names = {e["entity_id"]: e.get("name") for e in (first.get("data") or {}).get("entities", [])}
    out = []
    for i, (stamp, event) in enumerate(_payloads(session, "/events")):
        if i == MAX_EVENTS:
            break
        kind = event.get("event_type") or "event"
        about = (event.get("data") or {}).get("entity_ids") or [event.get("robot_id")]
        about = ", ".join(names.get(e) or str(e) for e in about if e)
        out.append(
            {
                "id": f"ev-{i}",
                "sessionId": session.session_id,
                "timestampNs": stamp,
                "kind": kind,
                "label": f"{kind.replace('_', ' ')}: {about}" if about else kind.replace("_", " "),
                "severity": "info",
            }
        )
    return out
