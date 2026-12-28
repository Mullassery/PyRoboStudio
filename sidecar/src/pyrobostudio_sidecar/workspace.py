"""Which files the sidecar serves.

Given nothing, it serves the packaged sample data. Given any file of your own, it serves only
what you gave it: sample data never fills the gaps, since it would pass for yours.
"""
import argparse
import json
from dataclasses import dataclass, fields
from pathlib import Path


class WorkspaceError(ValueError):
    pass


@dataclass(frozen=True)
class Workspace:
    recording: Path | None = None
    dataset: Path | None = None
    tracks: Path | None = None
    terrain: Path | None = None
    eval_report: Path | None = None
    syncfleet: Path | None = None
    world: Path | None = None
    rosbag: Path | None = None
    networkintel: Path | None = None
    mission: Path | None = None

    def __post_init__(self) -> None:
        for name, path in self.given().items():
            if not path.exists():
                raise WorkspaceError(f"{name.replace('_', ' ')}: no such file or folder: {path}")

    def given(self) -> dict[str, Path]:
        return {f.name: p for f in fields(self) if (p := getattr(self, f.name)) is not None}

    @property
    def is_sample(self) -> bool:
        return not self.given()


HELP = {
    "recording": "roboreco or other MCAP recording with JSON messages, for example from PyRoboSimulator",
    "dataset": "LeRobot v3.0 dataset folder, for example from PyRoboFrames",
    "tracks": "tracks export (JSON) from PyRoboVision",
    "terrain": "terrain regions (JSON) from pyterrain_map.export_regions",
    "eval_report": "eval-report-v1 (JSON) from PyRoboVision",
    "syncfleet": "a SyncFleet node's syncfleet.db",
    "world": "world_spec.json from PyRoboSimulator",
    "rosbag": "ROS 2 bag (.db3)",
    "networkintel": "PyNetworkIntel database",
    "mission": "mission manifest (JSON)",
}


def add_arguments(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group(
        "your own data", "Give any of these to serve them instead of the packaged sample data."
    )
    for name, text in HELP.items():
        group.add_argument(f"--{name.replace('_', '-')}", type=Path, metavar="PATH", help=text)


def from_arguments(args: argparse.Namespace) -> Workspace:
    return Workspace(**{name: getattr(args, name) for name in HELP})


def _load_schema(path: Path, schema: str) -> dict:
    data = json.loads(Path(path).read_text())
    found = data.get("schema_version") if isinstance(data, dict) else None
    if found != schema:
        raise WorkspaceError(f"{path}: expected schema_version {schema!r}, found {found!r}")
    return data


def load_terrain(path: Path) -> list[dict]:
    """The regions of a ``terrain-regions-v1`` file written by ``pyterrain_map.export_regions``."""
    regions = _load_schema(path, "terrain-regions-v1").get("regions")
    required = {"cellId", "confidence", "ageNs", "sourceRobot", "conflict", "centroid"}
    if not isinstance(regions, list) or any(not required <= set(r) for r in regions):
        raise WorkspaceError(f"{path}: every region needs {sorted(required)}")
    return regions


def load_eval_report(path: Path) -> dict:
    """An ``eval-report-v1`` file written by PyRoboVision."""
    return _load_schema(path, "eval-report-v1")
