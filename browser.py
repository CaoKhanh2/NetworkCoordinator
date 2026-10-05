"""Loi vao mong: logic that nam o core/browser.py.

File nay ton tai de giu nguyen cach chay/import cu (vd `import browser`,
`.venv\\Scripts\\python.exe browser.py --browser chrome`) sau khi don code vao
package core/. guiapp/app.py cung goi file nay (khong phai core/browser.py
truc tiep) de mo cua so trinh duyet song song.
"""

from core.browser import *  # noqa: F401,F403
from core.browser import _main

if __name__ == "__main__":
    _main()
