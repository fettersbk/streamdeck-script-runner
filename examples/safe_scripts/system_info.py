"""Benign diagnostic sample script for ScriptDeck Runner."""

from __future__ import annotations

import os
import platform
import sys
from datetime import datetime, timezone


def main() -> int:
    label = sys.argv[1] if len(sys.argv) > 1 else "Default Key"
    now = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
    print(f"[{now}] ScriptDeck diagnostic triggered by: {label}")
    print(f"Python {platform.python_version()} on {platform.platform()}")
    print(f"Working dir: {os.getcwd()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
