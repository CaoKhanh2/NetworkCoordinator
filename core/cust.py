"""cust.py - open a CUST shell/tool that reaches the Internet via the HTTP proxy (CUS network).

Idea: coordinator.py --serve runs both proxies (SOCKS5 1080 for browsers, HTTP
1081 for CLI tools) bound to the CUS Wi-Fi source IP. cust.py only presets the
HTTP_PROXY/HTTPS_PROXY/NO_PROXY environment variables and launches a shell or a
command -> ONLY that process tree goes out via CUS; the rest of the machine
still uses LGIT (default route).

This is per-process environment, so system settings are NOT touched; closing
the shell puts everything back. cust.py does NOT need admin rights (only
coordinator --serve does).

Usage:
  .venv/Scripts/python.exe cust.py shell            # open a shell with the proxy set
  .venv/Scripts/python.exe cust.py run -- curl https://api.ipify.org
  .venv/Scripts/python.exe cust.py check            # test egress through the proxy
  .venv/Scripts/python.exe cust.py claude           # an app from launcher.apps
  .venv/Scripts/python.exe cust.py env              # print set-variable lines to source by hand

IMPORTANT (see README): CUST shell = tools that need the Internet (claude/codex/git);
internal/DB work belongs in a NORMAL shell. DB clients (psql/mysql/sqlcmd/JDBC) are
raw TCP and ignore HTTP_PROXY -> they use LGIT even inside a CUST shell.

All runtime messages stay ASCII-only (avoids crashing the cp1252 console on Windows).
"""

import os
import shutil
import socket
import subprocess
import sys
import urllib.request

import psutil

from . import coordinator

# Proxy variables set for the child (upper + lower case, since tools read them inconsistently).
_PROXY_ENV_KEYS = ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy")
# ALL_PROXY (socks) must be REMOVED: Claude Code has no SOCKS support and Codex is
# unreliable with SOCKS5 on Windows -> keep only the HTTP proxy.
_ALL_PROXY_KEYS = ("ALL_PROXY", "all_proxy")


def _http_proxy_url(cfg):
    return "http://%s:%d" % (cfg["proxy"]["listen_host"], cfg["proxy"]["http_port"])


def _proxy_reachable(host, port, timeout=1.5):
    """True if a TCP connection to the HTTP proxy works (coordinator --serve is running)."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _build_env(cfg):
    """Child env: set HTTP_PROXY/HTTPS_PROXY + NO_PROXY, REMOVE ALL_PROXY.

    Does NOT set NODE_EXTRA_CA_CERTS: traffic via CUS sees the upstream's real
    certificate, not LGIT's MITM -> no corporate CA needed.
    """
    env = os.environ.copy()
    url = _http_proxy_url(cfg)
    for k in _PROXY_ENV_KEYS:
        env[k] = url
    no_proxy = ",".join(cfg["launcher"]["no_proxy"])
    env["NO_PROXY"] = no_proxy
    env["no_proxy"] = no_proxy
    for k in _ALL_PROXY_KEYS:
        env.pop(k, None)
    return env


def _pick_shell(cfg):
    """Pick the shell to open: config.launcher.shell > pwsh > powershell > cmd."""
    shell = cfg["launcher"]["shell"]
    if shell:
        return [shell]
    for cand in ("pwsh", "powershell", "cmd"):
        if shutil.which(cand):
            return [cand]
    return ["cmd"]


def _resolve_argv(argv):
    """Resolve argv[0] via PATH. .cmd/.bat (npm shims: claude.cmd..., code.cmd) run via cmd.
    Returns argv for subprocess: a list, or a ready command line for batch files.

    /s plus the outer quotes keep cmd from stripping the inner ones, which breaks
    "...\\Microsoft VS Code\\bin\\code.cmd" as soon as another argument is quoted too."""
    if not argv:
        return argv
    exe = shutil.which(argv[0])
    if exe is None:
        return argv  # let subprocess report a clear error
    low = exe.lower()
    if low.endswith(".cmd") or low.endswith(".bat"):
        return 'cmd /s /c "%s"' % subprocess.list2cmdline([exe] + list(argv[1:]))
    return [exe] + list(argv[1:])


def app_argv(cfg, name):
    """Command line of a launcher.apps entry, as a list."""
    base = cfg["launcher"]["apps"][name]
    return base.split() if isinstance(base, str) else list(base)


def _vscode_flags(cfg):
    """VS Code's window is Chromium, which ignores HTTP_PROXY on Windows: it needs the
    proxy as flags. Extensions and terminals still get it from the environment."""
    return ["--proxy-server=" + _http_proxy_url(cfg),
            "--proxy-bypass-list=" + ";".join(cfg["launcher"]["no_proxy"])]


def vscode_conflict(argv):
    """True if VS Code is already open: it would take over the launch and ignore the proxy.

    A separate --user-data-dir is its own instance, so it never conflicts. code.lock holds
    the main process PID; it can be stale after a crash, hence the process name check."""
    if any(a.startswith("--user-data-dir") for a in argv):
        return False
    try:
        with open(os.path.join(os.environ.get("APPDATA", ""), "Code", "code.lock")) as f:
            return psutil.Process(int(f.read())).name().lower() == "code.exe"
    except (OSError, ValueError, psutil.Error):
        return False


def _spawn(argv, env):
    """Run argv with env (inherits the console -> supports TUIs like Claude Code). Returns rc."""
    argv = _resolve_argv(argv)
    try:
        return subprocess.run(argv, env=env).returncode
    except (FileNotFoundError, OSError) as exc:
        print("[cust] ERROR: could not run '%s': %r" % (argv[0] if argv else "?", exc), file=sys.stderr)
        return 127


def _check_egress(cfg):
    """End-to-end test: fetch ipify THROUGH the HTTP proxy. Success = CUS path works."""
    url = _http_proxy_url(cfg)
    handler = urllib.request.ProxyHandler({"http": url, "https": url})
    opener = urllib.request.build_opener(handler)
    try:
        with opener.open("https://api.ipify.org?format=json", timeout=15) as resp:
            data = resp.read().decode("ascii", "ignore").strip()
        print("[cust] egress via CUS OK -> %s" % data)
        print("[cust] (LGIT and Wi-Fi may NAT to the same public IP; the surest proof of")
        print("[cust]  split traffic is netstat: Local Address = Wi-Fi IP 172.16.x)")
        return 0
    except Exception as exc:  # noqa: BLE001
        print("[cust] ERROR testing egress through the proxy: %r" % exc, file=sys.stderr)
        print("[cust] Check that coordinator.py --serve is still running and CUS Wi-Fi is connected.", file=sys.stderr)
        return 1


def _print_env(cfg):
    """Print set-variable lines for the user to source by hand (debug/optional)."""
    url = _http_proxy_url(cfg)
    no_proxy = ",".join(cfg["launcher"]["no_proxy"])
    print("# PowerShell:")
    print('$env:HTTP_PROXY = "%s"; $env:HTTPS_PROXY = "%s"' % (url, url))
    print('$env:NO_PROXY = "%s"' % no_proxy)
    print("Remove-Item Env:ALL_PROXY -ErrorAction SilentlyContinue")
    print("# cmd:")
    print("set HTTP_PROXY=%s" % url)
    print("set HTTPS_PROXY=%s" % url)
    print("set NO_PROXY=%s" % no_proxy)
    print("set ALL_PROXY=")


def _print_usage():
    print("cust.py - open a CUST shell/tool that reaches the Internet via the HTTP proxy (CUS network).")
    print("Usage: .venv/Scripts/python.exe cust.py [--config PATH] <command> [args]")
    print("  shell            open a shell (pwsh/powershell/cmd) with the proxy env set")
    print("  run -- <cmd...>  run one command with the proxy env")
    print("  check            test egress through the proxy (prints the CUS public IP)")
    print("  env              print set-variable lines to source by hand")
    print("  <app>            run an app from launcher.apps (e.g. claude, codex, zed, vscode)")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)

    # --config PATH (before the command) - optional.
    config_path = coordinator.DEFAULT_CONFIG
    if argv and argv[0] == "--config":
        if len(argv) < 2:
            print("[cust] --config needs a path.", file=sys.stderr)
            return 2
        config_path = argv[1]
        argv = argv[2:]

    if not argv or argv[0] in ("-h", "--help", "help"):
        _print_usage()
        return 0 if argv else 2

    cmd, rest = argv[0], argv[1:]
    cfg = coordinator.load_config(config_path)

    # 'env' only prints text; it does not need the proxy running.
    if cmd == "env":
        _print_env(cfg)
        return 0

    # Every other command needs the proxy running -> check first, explain clearly if not.
    host = cfg["proxy"]["listen_host"]
    http_port = cfg["proxy"]["http_port"]
    if not _proxy_reachable(host, http_port):
        print("[cust] ERROR: could not connect to HTTP proxy %s:%d." % (host, http_port), file=sys.stderr)
        print("[cust] Run this first (ADMIN terminal):", file=sys.stderr)
        print("[cust]   .venv/Scripts/python.exe coordinator.py --serve", file=sys.stderr)
        return 2

    env = _build_env(cfg)

    if cmd == "check":
        return _check_egress(cfg)

    if cmd == "shell":
        shell_argv = _pick_shell(cfg)
        print("[cust] opening CUST shell (HTTP_PROXY -> %s). Type 'exit' to close." % _http_proxy_url(cfg))
        return _spawn(shell_argv, env)

    if cmd == "run":
        # Accept both 'cust run -- <cmd>' and 'cust run <cmd>'.
        if rest and rest[0] == "--":
            rest = rest[1:]
        if not rest:
            print("[cust] ERROR: 'run' needs a command. E.g.: cust run -- curl https://api.ipify.org", file=sys.stderr)
            return 2
        return _spawn(rest, env)

    # cmd is an app name from launcher.apps (e.g. 'claude', 'codex').
    apps = cfg["launcher"]["apps"]
    if cmd in apps:
        app = app_argv(cfg, cmd) + rest
        if cmd == "vscode":
            if vscode_conflict(app):
                print("[cust] ERROR: VS Code is already open and would keep its current network.", file=sys.stderr)
                print("[cust] Close all VS Code windows, then try again.", file=sys.stderr)
                return 2
            app += _vscode_flags(cfg)
        print("[cust] running '%s' via CUS (HTTP_PROXY -> %s)." % (cmd, _http_proxy_url(cfg)))
        return _spawn(app, env)

    print("[cust] ERROR: unknown command: %s" % cmd, file=sys.stderr)
    _print_usage()
    return 2


if __name__ == "__main__":
    sys.exit(main())
