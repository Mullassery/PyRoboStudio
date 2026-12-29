"""foxglove-sdk WebSocket transport wired into the sidecar (per ADR-0002).

Advertises the recorded fixture topics as JSON channels and publishes the
fixture message stream with real log times, so a viewer can play back the
recorded session. A recording of your own is repeated at its own pace. Read-only: Service/capabilities never include publishing.
"""
import json
import threading
import time
from pathlib import Path

import foxglove
from mcap.reader import make_reader

from pyrobostudio_sidecar.paths import FIXTURES

PORT = 9887


class WsTransport:
    def __init__(self, fixture: Path | None = None, port: int = PORT, play: bool = False) -> None:
        """``play`` repeats the recording at its own pace for as long as the server runs."""
        self.fixture = fixture or (FIXTURES / "sample_session.mcap")
        self.play = play
        self._stopping = threading.Event()
        self._player: threading.Thread | None = None
        self.port = port
        self._server: foxglove.WebSocketServer | None = None
        self.loaded = False
        self.starting = False

    def start(self) -> foxglove.WebSocketServer:
        if self._server:
            return self._server
        with open(self.fixture, "rb") as fp:
            if next(iter(make_reader(fp).iter_messages()), None) is None:
                raise ValueError(f"{self.fixture}: recording has no messages")
        self.starting = True
        self._server = foxglove.start_server(
            name="pyrobostudio-sidecar-ws",
            port=self.port,
            capabilities=[foxglove.Capability.Time],
            supported_encodings=["json"],
        )
        self.starting = False
        self.loaded = True
        if self.play:
            self._stopping.clear()
            self._player = threading.Thread(target=self._play_forever, daemon=True)
            self._player.start()
        else:
            self.replay()
        return self._server

    def _play_forever(self) -> None:
        while not self._stopping.is_set():
            started = time.monotonic()
            self.replay(started)
            self._stopping.wait(0.5)  # so that a very short recording does not spin

    def replay(self, started: float | None = None) -> int:
        """Publish the fixture stream to currently-connected clients.

        Returns the number of messages logged. Called from start() (startup
        burst) and available for benchmarks / future playback loops so a
        client that is already connected can receive the stream. With ``started``
        (from ``time.monotonic()``) each message waits for its turn.
        """
        if not self._server:
            raise RuntimeError("replay() called before start()")
        count = 0
        first_ns: int | None = None
        with open(self.fixture, "rb") as fp:
            for _schema, channel, message in make_reader(fp).iter_messages():
                try:
                    payload = json.loads(message.data)
                except (ValueError, UnicodeDecodeError):
                    continue
                if started is not None:
                    first_ns = message.log_time if first_ns is None else first_ns
                    due = started + (message.log_time - first_ns) / 1e9
                    if self._stopping.wait(max(0.0, due - time.monotonic())):
                        break
                    if self._server:
                        self._server.broadcast_time(message.log_time)
                foxglove.log(channel.topic, payload, log_time=message.log_time)
                count += 1
        return count

    def stop(self) -> None:
        self.loaded = False
        self._stopping.set()
        if self._player:
            self._player.join(timeout=5)
            self._player = None
        if self._server:
            self._server.stop()
            self._server = None
