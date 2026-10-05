"""Loi vao mong: logic that nam o core/coordinator.py.

File nay ton tai de giu nguyen cach chay/import cu (vd
`.venv\\Scripts\\python.exe coordinator.py --config config.yaml`,
`.venv\\Scripts\\python.exe coordinator.py --serve`) sau khi don code vao
package core/.
"""

import sys

from core.coordinator import *  # noqa: F401,F403
from core.coordinator import main

if __name__ == "__main__":
    sys.exit(main())
