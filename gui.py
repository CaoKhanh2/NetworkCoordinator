"""Thin entry point for the desktop GUI; the real logic is in the guiapp/ package.

Launched by gui.vbs and by the GUI's "Relaunch as Admin", so keep this path.

Run (recommended; no console, logs show in the GUI):
  .venv/Scripts/pythonw.exe gui.py
Or keep a console for extra log output:
  .venv/Scripts/python.exe gui.py
"""

from guiapp.app import main

if __name__ == "__main__":
    main()
