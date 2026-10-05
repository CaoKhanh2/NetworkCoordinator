"""Loi vao mong: logic that nam o core/netdetect.py.

File nay ton tai de giu nguyen cach chay/import cu (vd `import netdetect`,
`.venv\\Scripts\\python.exe netdetect.py`) sau khi don code vao package core/.
"""

from core.netdetect import *  # noqa: F401,F403
from core.netdetect import _main

if __name__ == "__main__":
    _main()
