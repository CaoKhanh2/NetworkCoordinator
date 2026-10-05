"""Loi vao mong: logic that nam o core/proxy.py.

File nay ton tai de giu nguyen cach chay/import cu (vd `from proxy import
open_upstream`, `.venv\\Scripts\\python.exe proxy.py --bind-ip ...`) sau khi
don code vao package core/.
"""

import asyncio

from core.proxy import *  # noqa: F401,F403
from core.proxy import _main

if __name__ == "__main__":
    try:
        asyncio.run(_main())
    except KeyboardInterrupt:
        print("\n[proxy] stopped.")
