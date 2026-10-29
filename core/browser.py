"""Launch Chrome/Edge with the SOCKS5 proxy and a separate profile.

Spec 5.3: open a browser pointed at the local proxy, using its own
user-data-dir so this window is isolated from the normal profile (no shared
cookies/sessions, and it can be closed on its own during cleanup). Returns a
subprocess.Popen so the coordinator can manage its lifetime.

Chromium with --proxy-server="socks5://..." resolves DNS through the proxy by
default (remote DNS) -> as intended: both TCP and DNS go over Wi-Fi.

Runtime messages stay ASCII-only (avoids crashing the cp1252 console on Windows).

Standalone: .venv\\Scripts\\python.exe -m core.browser
"""

import os
import subprocess
import sys
import tempfile

# Default install locations, tried in order.
_EDGE_PATHS = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)
_CHROME_PATHS = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
)


def _first_existing(paths):
    for p in paths:
        if p and os.path.isfile(p):
            return p
    return None


def find_browser_path(browser="edge"):
    """Return the exe path for 'edge' or 'chrome'. None if not found."""
    if browser == "edge":
        return _first_existing(_EDGE_PATHS)
    if browser == "chrome":
        return _first_existing(_CHROME_PATHS)
    raise ValueError("browser must be 'edge' or 'chrome', got: %r" % browser)


# Private-mode flag per Chromium flavor: Chrome uses --incognito, Edge uses --inprivate.
_PRIVATE_FLAG = {"chrome": "--incognito", "edge": "--inprivate"}


def _make_profile_dir(browser):
    """Create a temporary profile directory for the proxied window."""
    return tempfile.mkdtemp(prefix="netcoord-%s-" % browser)


def launch(browser="edge", proxy="socks5://127.0.0.1:1080", profile_dir=None,
           browser_path=None, start_url=None, incognito=False):
    """Launch the browser with the proxy and its own profile. Returns (Popen, profile_dir).

    - browser: 'edge' | 'chrome'
    - proxy: proxy-server string, e.g. 'socks5://127.0.0.1:1080'
    - profile_dir: user-data-dir; None -> create a temp directory
    - browser_path: force the exe path; None -> auto-detect
    - start_url: URL to open first (e.g. a 'what is my IP' page to verify)
    - incognito: True -> open in private mode (--incognito / --inprivate). Still
      keeps a separate --user-data-dir so it is a separate instance WITH the
      proxy (not attached to the normal Chrome/Edge running on the corporate network).
    """
    exe = browser_path or find_browser_path(browser)
    if not exe:
        raise RuntimeError(
            "%s not found. Install it or pass browser_path/--browser-path." % browser
        )
    if profile_dir is None:
        profile_dir = _make_profile_dir(browser)
    else:
        os.makedirs(profile_dir, exist_ok=True)

    args = [
        exe,
        '--proxy-server=%s' % proxy,
        '--user-data-dir=%s' % profile_dir,
        # New window, not attached to an already running Edge/Chrome instance (if any):
        '--no-first-run',
        '--no-default-browser-check',
        '--new-window',
    ]
    if incognito:
        args.append(_PRIVATE_FLAG.get(browser, "--incognito"))
    if start_url:
        args.append(start_url)

    proc = subprocess.Popen(args)
    print("[browser] launched %s%s (pid=%s)" % (browser, " (private)" if incognito else "", proc.pid))
    print("[browser] proxy=%s" % proxy)
    print("[browser] profile=%s" % profile_dir)
    return proc, profile_dir


def _main():
    import argparse

    parser = argparse.ArgumentParser(description="Launch a browser with the SOCKS5 proxy and a separate profile.")
    parser.add_argument("--browser", choices=["edge", "chrome"], default="edge")
    parser.add_argument("--proxy", default="socks5://127.0.0.1:1080")
    parser.add_argument("--profile-dir", default=None)
    parser.add_argument("--browser-path", default=None)
    parser.add_argument("--incognito", action="store_true", help="open in private mode")
    parser.add_argument("--url", default="https://api.ipify.org?format=json")
    args = parser.parse_args()

    path = find_browser_path(args.browser)
    print("[browser] detected %s -> %s" % (args.browser, path or "(not found)"))
    if not path and not args.browser_path:
        sys.exit(1)

    proc, profile_dir = launch(
        browser=args.browser,
        proxy=args.proxy,
        profile_dir=args.profile_dir,
        browser_path=args.browser_path,
        start_url=args.url,
        incognito=args.incognito,
    )
    print("[browser] close the window to exit...")
    proc.wait()
    print("[browser] closed.")


if __name__ == "__main__":
    _main()
