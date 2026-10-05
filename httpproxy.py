"""Loi vao mong: logic that nam o core/httpproxy.py.

File nay ton tai de giu nguyen cach chay/import cu (vd
`.venv\\Scripts\\python.exe httpproxy.py --bind-ip ...`) sau khi don code vao
package core/.
"""

import asyncio

from core.httpproxy import *  # noqa: F401,F403
from core.httpproxy import _main

if __name__ == "__main__":
    try:
        asyncio.run(_main())
    except KeyboardInterrupt:
        print("\n[httpproxy] stopped.")
