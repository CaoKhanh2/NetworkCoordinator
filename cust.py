"""Thin entry point; the real logic is in core/cust.py.

IMPORTANT: keep this file at the repo root, named exactly 'cust.py'. Shortcuts
OUTSIDE the repo (a .cmd on PATH, a PowerShell $PROFILE function) call it as:
  D:\\NetworkCoordinator\\.venv\\Scripts\\python.exe D:\\NetworkCoordinator\\cust.py claude

This file only re-exports core.cust and calls main().
"""

import sys

from core.cust import *  # noqa: F401,F403
from core.cust import main

if __name__ == "__main__":
    sys.exit(main())
