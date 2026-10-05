"""cust.py — mo mot CUST shell/tool di Internet qua HTTP proxy (mang CUS).

Y tuong: coordinator.py --serve dang chay 2 proxy (SOCKS5 1080 cho browser, HTTP
1081 cho CLI) bind vao source IP Wi-Fi CUS. cust.py chi cam san bien moi truong
HTTP_PROXY/HTTPS_PROXY/NO_PROXY roi launch 1 shell hoac 1 lenh -> RIENG cay tien
trinh do di ra CUS; toan bo phan con lai cua may van di LGIT (default route).

Vi day la env cua tung tien trinh nen KHONG dung toi cau hinh he thong, dong shell
la moi thu tro ve nhu cu. cust.py KHONG can quyen admin (chi coordinator --serve can).

Cach dung:
  .venv/Scripts/python.exe cust.py shell            # mo shell da cam proxy
  .venv/Scripts/python.exe cust.py run -- curl https://api.ipify.org
  .venv/Scripts/python.exe cust.py check            # test egress qua proxy
  .venv/Scripts/python.exe cust.py claude           # app trong launcher.apps
  .venv/Scripts/python.exe cust.py env              # in cac dong set bien de source tay

QUAN TRONG (ghi trong README): CUST shell = tool can Internet (claude/codex/git);
viec noi bo/DB nen lam o shell THUONG. DB client (psql/mysql/sqlcmd/JDBC) la raw TCP,
khong doc HTTP_PROXY -> tu di LGIT du chay trong CUST shell.

Moi thong bao runtime giu ASCII-only (tranh crash console cp1252 tren Windows).
"""

import os
import shutil
import socket
import subprocess
import sys
import urllib.request

from . import coordinator

# Cac bien proxy set cho child (ca hoa + thuong vi tool doc khong nhat quan).
_PROXY_ENV_KEYS = ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy")
# ALL_PROXY (socks) phai bi XOA: Claude Code khong ho tro SOCKS, Codex khong on
# dinh voi SOCKS5 tren Windows -> chi de HTTP proxy.
_ALL_PROXY_KEYS = ("ALL_PROXY", "all_proxy")


def _http_proxy_url(cfg):
    return "http://%s:%d" % (cfg["proxy"]["listen_host"], cfg["proxy"]["http_port"])


def _proxy_reachable(host, port, timeout=1.5):
    """True neu ket noi TCP toi HTTP proxy duoc (coordinator --serve dang chay)."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _build_env(cfg):
    """Env cho child: cam HTTP_PROXY/HTTPS_PROXY + NO_PROXY, XOA ALL_PROXY.

    KHONG set NODE_EXTRA_CA_CERTS: traffic qua CUS gap cert that cua upstream, khong
    phai MITM cua LGIT -> khong can CA cong ty.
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
    """Chon shell de mo: config.launcher.shell > pwsh > powershell > cmd."""
    shell = cfg["launcher"]["shell"]
    if shell:
        return [shell]
    for cand in ("pwsh", "powershell", "cmd"):
        if shutil.which(cand):
            return [cand]
    return ["cmd"]


def _resolve_argv(argv):
    """Resolve argv[0] qua PATH. .cmd/.bat (npm shim: claude.cmd...) phai chay qua
    'cmd /c' vi CreateProcess khong tu chay batch. Tra ve argv de subprocess dung."""
    if not argv:
        return argv
    exe = shutil.which(argv[0])
    if exe is None:
        return argv  # de subprocess bao loi ro rang
    low = exe.lower()
    if low.endswith(".cmd") or low.endswith(".bat"):
        return ["cmd", "/c", exe] + list(argv[1:])
    return [exe] + list(argv[1:])


def _spawn(argv, env):
    """Chay argv voi env (ke thua console -> ho tro TUI nhu Claude Code). Tra ve rc."""
    argv = _resolve_argv(argv)
    try:
        return subprocess.run(argv, env=env).returncode
    except (FileNotFoundError, OSError) as exc:
        print("[cust] LOI: khong chay duoc '%s': %r" % (argv[0] if argv else "?", exc), file=sys.stderr)
        return 127


def _check_egress(cfg):
    """Test end-to-end: fetch ipify QUA HTTP proxy. Thanh cong = duong CUS thong."""
    url = _http_proxy_url(cfg)
    handler = urllib.request.ProxyHandler({"http": url, "https": url})
    opener = urllib.request.build_opener(handler)
    try:
        with opener.open("https://api.ipify.org?format=json", timeout=15) as resp:
            data = resp.read().decode("ascii", "ignore").strip()
        print("[cust] egress qua CUS OK -> %s" % data)
        print("[cust] (LGIT/Wi-Fi co the NAT ra cung public IP; bang chung tach luong")
        print("[cust]  chac chan nhat la netstat: Local Address = IP Wi-Fi 172.16.x)")
        return 0
    except Exception as exc:  # noqa: BLE001
        print("[cust] LOI khi test egress qua proxy: %r" % exc, file=sys.stderr)
        print("[cust] Kiem tra coordinator.py --serve con chay + Wi-Fi CUS con noi.", file=sys.stderr)
        return 1


def _print_env(cfg):
    """In cac dong set bien moi truong de nguoi dung source tay (debug/tuy chon)."""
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
    print("cust.py - mo CUST shell/tool di Internet qua HTTP proxy (mang CUS).")
    print("Dung: .venv/Scripts/python.exe cust.py [--config PATH] <lenh> [args]")
    print("  shell            mo shell (pwsh/powershell/cmd) da cam san proxy env")
    print("  run -- <cmd...>  chay 1 lenh voi proxy env")
    print("  check            test egress qua proxy (in public IP CUS)")
    print("  env              in cac dong set bien moi truong de source tay")
    print("  <app>            chay app trong launcher.apps (vd: claude, codex)")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)

    # --config PATH (dat truoc lenh) — tuy chon.
    config_path = coordinator.DEFAULT_CONFIG
    if argv and argv[0] == "--config":
        if len(argv) < 2:
            print("[cust] --config can duong dan.", file=sys.stderr)
            return 2
        config_path = argv[1]
        argv = argv[2:]

    if not argv or argv[0] in ("-h", "--help", "help"):
        _print_usage()
        return 0 if argv else 2

    cmd, rest = argv[0], argv[1:]
    cfg = coordinator.load_config(config_path)

    # 'env' chi in text, khong can proxy dang chay.
    if cmd == "env":
        _print_env(cfg)
        return 0

    # Cac lenh con lai deu can proxy dang chay -> kiem tra truoc, bao ro neu chua co.
    host = cfg["proxy"]["listen_host"]
    http_port = cfg["proxy"]["http_port"]
    if not _proxy_reachable(host, http_port):
        print("[cust] LOI: khong ket noi duoc HTTP proxy %s:%d." % (host, http_port), file=sys.stderr)
        print("[cust] Chay truoc (terminal ADMIN):", file=sys.stderr)
        print("[cust]   .venv/Scripts/python.exe coordinator.py --serve", file=sys.stderr)
        return 2

    env = _build_env(cfg)

    if cmd == "check":
        return _check_egress(cfg)

    if cmd == "shell":
        shell_argv = _pick_shell(cfg)
        print("[cust] mo CUST shell (HTTP_PROXY -> %s). Go 'exit' de dong." % _http_proxy_url(cfg))
        return _spawn(shell_argv, env)

    if cmd == "run":
        # Ho tro 'cust run -- <cmd>' lan 'cust run <cmd>'.
        if rest and rest[0] == "--":
            rest = rest[1:]
        if not rest:
            print("[cust] LOI: 'run' can 1 lenh. Vd: cust run -- curl https://api.ipify.org", file=sys.stderr)
            return 2
        return _spawn(rest, env)

    # cmd la ten app trong launcher.apps (vd 'claude', 'codex').
    apps = cfg["launcher"]["apps"]
    if cmd in apps:
        base = apps[cmd]
        base_argv = base.split() if isinstance(base, str) else list(base)
        print("[cust] chay '%s' qua CUS (HTTP_PROXY -> %s)." % (cmd, _http_proxy_url(cfg)))
        return _spawn(base_argv + rest, env)

    print("[cust] LOI: lenh khong biet: %s" % cmd, file=sys.stderr)
    _print_usage()
    return 2


if __name__ == "__main__":
    sys.exit(main())
