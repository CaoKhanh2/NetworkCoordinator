"""Loi vao mong: logic that nam o core/cust.py.

QUAN TRONG: giu nguyen file nay o goc du an voi ten 'cust.py' - day la duong
dan duoc tham chieu boi shortcut BEN NGOAI repo (vd file .cmd trong PATH,
ham trong PowerShell $PROFILE) nhu:
  D:\\NetworkCoordinator\\.venv\\Scripts\\python.exe D:\\NetworkCoordinator\\cust.py claude

Logic that (env proxy, chon shell, cac subcommand) da chuyen sang
core/cust.py; file nay chi re-export + goi main().
"""

import sys

from core.cust import *  # noqa: F401,F403
from core.cust import main

if __name__ == "__main__":
    sys.exit(main())
