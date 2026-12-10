"""Where the sidecar's recorded-mode sample data lives.

The fixtures ship inside the package, so an installed sidecar serves them out
of the box. Set ``PYROBOSTUDIO_FIXTURES`` to serve a different directory.
"""
import os
from pathlib import Path

PACKAGED_FIXTURES = Path(__file__).resolve().parent / "fixtures"
FIXTURES = Path(os.environ.get("PYROBOSTUDIO_FIXTURES") or PACKAGED_FIXTURES)
