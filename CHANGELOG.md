# Changelog

All notable changes to this project are documented here. The format is based
on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added

- The sidecar opens your own files: `--recording`, `--dataset`, `--tracks`, `--terrain`,
  `--eval-report`, `--syncfleet`, `--world`, `--rosbag`, `--networkintel`, `--mission`. Until now
  it could only serve its sample data. Sample data never fills in for what you did not give.
- Stack overview panel, with evaluation reports from PyRoboVision.
- `--ws-port`. The Foxglove WebSocket repeats your recording at its own pace.
- The hand-off check covers PyRoboFrames and PyRoboVision to PyTerrainMap, terrain and
  evaluation to PyRoboStudio, and everything at once in one sidecar.

### Changed

- The status line says whether you are looking at sample data.
- The browser tests take `SIDECAR_PORT`, `SIDECAR_WS_PORT` and `WEB_PORT`. They stop whatever
  runs on the sidecar's port, which could be a Studio you have open.

### Fixed

- The ROS graph never drew its connections, and sometimes opened outside the view.
- The terrain map was never drawn: the canvas was not created, colours were almost black, and it
  always looked at New York. The simulated cells were not valid H3 cells.
- Episodes in a second or later data file of a dataset could not be read.
- The SyncFleet panel missed the newest changes of a running node.
- `/topics/{id}/samples` ignored `max`.
- `pyrobostudio-sidecar` (0.1.1) starts on a plain `pip install`. The recorded
  sample data now ships inside the package (`pyrobostudio_sidecar/fixtures`,
  moved from `sidecar/fixtures`), so the server no longer fails with
  "fixture missing". `PYROBOSTUDIO_FIXTURES` or `--fixtures DIR` serves
  another directory.
- `pyrobostudio-sidecar --help` prints usage instead of starting the server,
  and the command takes `--host`, `--port` and `--version`.
