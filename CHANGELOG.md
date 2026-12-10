# Changelog

All notable changes to this project are documented here. The format is based
on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Fixed

- `pyrobostudio-sidecar` (0.1.1) starts on a plain `pip install`. The recorded
  sample data now ships inside the package (`pyrobostudio_sidecar/fixtures`,
  moved from `sidecar/fixtures`), so the server no longer fails with
  "fixture missing". `PYROBOSTUDIO_FIXTURES` or `--fixtures DIR` serves
  another directory.
- `pyrobostudio-sidecar --help` prints usage instead of starting the server,
  and the command takes `--host`, `--port` and `--version`.
