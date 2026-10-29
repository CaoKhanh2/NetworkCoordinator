"""Thin entry point for the main CLI; the real logic is in core/coordinator.py.

Kept so existing commands still work, e.g.
`.venv\\Scripts\\python.exe coordinator.py --config config.yaml` or
`.venv\\Scripts\\python.exe coordinator.py --serve`.
"""

import sys

from core.coordinator import *  # noqa: F401,F403
from core.coordinator import main

if __name__ == "__main__":
    sys.exit(main())
