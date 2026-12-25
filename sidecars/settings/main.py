#!/usr/bin/env python3
"""Antigravity sidecar entrypoint for DevScout Settings UI."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "skills" / "devscout" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import settings_server  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(settings_server.main(["--sidecar"]))
