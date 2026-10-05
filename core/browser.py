"""Launch Chrome/Edge voi SOCKS5 proxy + profile rieng.

Spec 5.3: mo browser tro vao proxy local, dung user-data-dir rieng de cua so
nay tach biet voi profile thuong (khong dung chung cookie/session, va de dong
rieng khi cleanup). Tra ve subprocess.Popen cho coordinator quan ly vong doi.

Chromium voi --proxy-server="socks5://..." mac dinh resolve DNS qua proxy
(remote DNS) -> dung y do: ca TCP lan DNS deu di duong Wi-Fi.

Thong bao runtime giu ASCII-only (tranh crash console cp1252 tren Windows).
"""

import os
import subprocess
import sys
import tempfile

# Vi tri cai dat mac dinh, thu lan luot.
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
    """Tra ve duong dan exe cua 'edge' hoac 'chrome'. None neu khong tim thay."""
    if browser == "edge":
        return _first_existing(_EDGE_PATHS)
    if browser == "chrome":
        return _first_existing(_CHROME_PATHS)
    raise ValueError("browser phai la 'edge' hoac 'chrome', nhan: %r" % browser)


# Co an danh theo tung Chromium: Chrome dung --incognito, Edge dung --inprivate.
_PRIVATE_FLAG = {"chrome": "--incognito", "edge": "--inprivate"}


def _make_profile_dir(browser):
    """Tao thu muc profile tam rieng cho cua so dung proxy."""
    return tempfile.mkdtemp(prefix="netcoord-%s-" % browser)


def launch(browser="edge", proxy="socks5://127.0.0.1:1080", profile_dir=None,
           browser_path=None, start_url=None, incognito=False):
    """Launch browser voi proxy + profile rieng. Tra ve (Popen, profile_dir).

    - browser: 'edge' | 'chrome'
    - proxy: chuoi proxy-server, vd 'socks5://127.0.0.1:1080'
    - profile_dir: thu muc user-data-dir; None -> tu tao thu muc tam
    - browser_path: ep duong dan exe; None -> tu do
    - start_url: URL mo san (vd trang 'what is my IP' de doi chieu)
    - incognito: True -> mo o che do an danh (--incognito / --inprivate). Van
      giu --user-data-dir rieng de la mot instance tach biet CO proxy (khong
      dinh vao Chrome/Edge thuong dang chay o mang cong ty).
    """
    exe = browser_path or find_browser_path(browser)
    if not exe:
        raise RuntimeError(
            "Khong tim thay %s. Cai dat hoac truyen browser_path/--browser-path." % browser
        )
    if profile_dir is None:
        profile_dir = _make_profile_dir(browser)
    else:
        os.makedirs(profile_dir, exist_ok=True)

    args = [
        exe,
        '--proxy-server=%s' % proxy,
        '--user-data-dir=%s' % profile_dir,
        # Cua so moi, khong dinh toi instance Edge/Chrome dang chay san (neu co):
        '--no-first-run',
        '--no-default-browser-check',
        '--new-window',
    ]
    if incognito:
        args.append(_PRIVATE_FLAG.get(browser, "--incognito"))
    if start_url:
        args.append(start_url)

    proc = subprocess.Popen(args)
    print("[browser] launched %s%s (pid=%s)" % (browser, " (an danh)" if incognito else "", proc.pid))
    print("[browser] proxy=%s" % proxy)
    print("[browser] profile=%s" % profile_dir)
    return proc, profile_dir


def _main():
    import argparse

    parser = argparse.ArgumentParser(description="Launch browser voi SOCKS5 proxy + profile rieng.")
    parser.add_argument("--browser", choices=["edge", "chrome"], default="edge")
    parser.add_argument("--proxy", default="socks5://127.0.0.1:1080")
    parser.add_argument("--profile-dir", default=None)
    parser.add_argument("--browser-path", default=None)
    parser.add_argument("--incognito", action="store_true", help="mo o che do an danh")
    parser.add_argument("--url", default="https://api.ipify.org?format=json")
    args = parser.parse_args()

    path = find_browser_path(args.browser)
    print("[browser] phat hien %s -> %s" % (args.browser, path or "(khong thay)"))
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
    print("[browser] dong cua so de ket thuc...")
    proc.wait()
    print("[browser] da dong.")


if __name__ == "__main__":
    _main()
