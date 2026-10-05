"""coordinator.py — entry point: ghep detect -> proxy -> browser -> cleanup.

Doc config.yaml (gop het tham so), bao dam Wi-Fi da noi, lay source IP card
Wi-Fi, chay SOCKS5 proxy bind vao IP do, roi mo browser tro vao proxy. Cho toi
khi browser dong hoac Ctrl+C, sau do tu don (kill browser + dung proxy).

Vi proxy quan ly noi bo nen KHONG con canh hai proxy dung cong nhu khi chay
proxy.py tay. Khong dung toi routing table / default gateway cua may.

Chay:
  .venv/Scripts/python.exe coordinator.py --config config.yaml

Thong bao runtime giu ASCII-only (tranh crash console cp1252 tren Windows).
"""

import argparse
import asyncio
import errno
import os
import shutil
import sys

import yaml

from . import browser, netdetect
from .proxy import run_proxy
from .httpproxy import run_http_proxy

DEFAULT_CONFIG = "config.yaml"


def load_config(path):
    """Doc config.yaml, tra ve dict da co default day du cho moi khoa."""
    cfg = {}
    if path and os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
    wifi = cfg.get("wifi") or {}
    proxy = cfg.get("proxy") or {}
    br = cfg.get("browser") or {}
    launcher = cfg.get("launcher") or {}
    return {
        "wifi": {
            "ssid": wifi.get("ssid") or "",
            "password": wifi.get("password") or "",
            "interface": wifi.get("interface") or "Wi-Fi",
            "bind_ip": wifi.get("bind_ip") or "",
        },
        "proxy": {
            "listen_host": proxy.get("listen_host") or "127.0.0.1",
            "listen_port": int(proxy.get("listen_port") or 1080),
            "http_port": int(proxy.get("http_port") or 1081),
            "dns_over_wifi": bool(proxy.get("dns_over_wifi", False)),
            "dns_servers": list(proxy.get("dns_servers") or ["1.1.1.1", "8.8.8.8"]),
        },
        "browser": {
            "type": (br.get("type") or "edge").lower(),
            "incognito": bool(br.get("incognito", False)),
            "path": br.get("path") or None,
            "profile_dir": br.get("profile_dir") or None,
        },
        "routing": {
            "prefer_lan_default": bool((cfg.get("routing") or {}).get("prefer_lan_default", False)),
            "lan_interface": (cfg.get("routing") or {}).get("lan_interface") or "Ethernet",
            "wifi_high_metric": int((cfg.get("routing") or {}).get("wifi_high_metric") or 700),
        },
        "launcher": {
            "shell": launcher.get("shell") or "",
            "no_proxy": list(launcher.get("no_proxy") or [
                "localhost", "127.0.0.1", "::1", "10.0.0.0/8", "192.168.0.0/16",
            ]),
            "apps": dict(launcher.get("apps") or {"claude": "claude", "codex": "codex"}),
        },
    }


def resolve_wifi_ip(cfg, cli_wifi_ip=None):
    """Tra ve source IP card Wi-Fi de bind.

    Uu tien: --wifi-ip (CLI) > wifi.bind_ip (config) > connect_wifi(ssid).
    connect_wifi tu bat radio neu Software Off va tu tao profile neu co password.
    """
    iface = cfg["wifi"]["interface"]
    if cli_wifi_ip:
        return cli_wifi_ip
    if cfg["wifi"]["bind_ip"]:
        return cfg["wifi"]["bind_ip"]
    ssid = cfg["wifi"]["ssid"]
    if not ssid:
        raise RuntimeError(
            "Khong co wifi.ssid trong config va cung khong truyen --wifi-ip/bind_ip."
        )
    print("[coord] dang bao dam Wi-Fi '%s' (interface '%s')..." % (ssid, iface))
    return netdetect.connect_wifi(ssid, password=cfg["wifi"]["password"], interface=iface)


async def _wait_browser(proc):
    """Cho browser dong (poll non-blocking de van bat duoc Ctrl+C)."""
    while proc.poll() is None:
        await asyncio.sleep(0.5)


def _apply_lan_default(cfg):
    """Nang metric Wi-Fi de LAN/cong ty thanh default route. Tra ve alias Wi-Fi
    da doi metric (de cleanup restore), hoac None neu khong doi gi."""
    if not cfg["routing"]["prefer_lan_default"]:
        return None
    iface = cfg["wifi"]["interface"]
    lan = cfg["routing"]["lan_interface"]
    metric = cfg["routing"]["wifi_high_metric"]

    if not netdetect.is_admin():
        print(
            "[coord] CANH BAO: routing.prefer_lan_default bat nhung KHONG co quyen "
            "admin -> khong doi duoc metric. App khac co the van di Wi-Fi. Chay lai "
            "terminal voi quyen Administrator de tach luong dung.",
            file=sys.stderr,
        )
        return None

    if netdetect.set_interface_metric(iface, metric):
        cur = netdetect.default_route_interface()
        print("[coord] nang metric '%s'=%d -> default route hien tai: %s"
              % (iface, metric, cur or "?"))
        if cur and lan.lower() not in cur.lower():
            print("[coord] LUU Y: default route chua phai '%s'. Tang "
                  "routing.wifi_high_metric trong config neu can." % lan)
        return iface
    print("[coord] CANH BAO: khong dat duoc metric cho '%s'." % iface, file=sys.stderr)
    return None


def _check_and_recover_wifi(cfg, state, metric_iface):
    """Sync (chay trong thread). Kiem Wi-Fi con noi dung SSID & IP khong; neu mat
    thi noi lai + re-assert metric, neu doi IP thi cap nhat. Tra ve message hoac
    None khi khong co gi thay doi."""
    ssid = cfg["wifi"]["ssid"]
    iface = cfg["wifi"]["interface"]
    cur_ssid = netdetect.get_current_ssid(iface)
    cur_ip = netdetect.find_wifi_ip(iface)

    if cur_ssid == ssid and cur_ip:
        if cur_ip != state["wifi_ip"]:
            old = state["wifi_ip"]
            state["wifi_ip"] = cur_ip
            return "Wi-Fi IP doi %s -> %s (proxy da chuyen sang IP moi)" % (old, cur_ip)
        return None

    # Mat ket noi (hoac sang SSID khac) -> noi lai.
    new_ip = netdetect.connect_wifi(ssid, password=cfg["wifi"]["password"], interface=iface)
    # Reconnect co the reset metric -> dat lai cho chac (neu dang quan ly metric).
    if metric_iface:
        netdetect.set_interface_metric(metric_iface, cfg["routing"]["wifi_high_metric"])
    state["wifi_ip"] = new_ip
    return "Wi-Fi '%s' mat ket noi -> da noi lai, IP moi = %s" % (ssid, new_ip)


async def _monitor_wifi(cfg, state, metric_iface, interval=5):
    """Dinh ky kiem tra Wi-Fi; tu noi lai + cap nhat IP cho proxy khi can.
    Cac lenh netsh/psutil la blocking nen chay trong executor de khong nghen proxy."""
    loop = asyncio.get_running_loop()
    while True:
        await asyncio.sleep(interval)
        try:
            msg = await loop.run_in_executor(
                None, _check_and_recover_wifi, cfg, state, metric_iface
            )
            if msg:
                print("[coord] " + msg)
        except Exception as exc:  # noqa: BLE001 - khong de monitor lam sap tool
            print("[coord] monitor Wi-Fi loi (se thu lai): %r" % exc)


async def _start_listener(factory, host, port, bind_cb, label, fatal):
    """Khoi dong 1 listener (run_proxy hoac run_http_proxy).

    Tra ve server, hoac None neu cong dang ban (EADDRINUSE/10048). fatal=True ->
    caller nen return 1; fatal=False -> chi canh bao roi tiep (vd HTTP proxy o che
    do browser). Loi OSError khac van propagate.
    """
    try:
        return await factory(host, port, bind_cb)
    except OSError as exc:
        if exc.errno in (errno.EADDRINUSE, 10048):
            lvl = "LOI" if fatal else "CANH BAO"
            print("[coord] %s: cong %d (%s) dang ban. Dong tool cu dang chay, hoac "
                  "doi cong trong config.yaml." % (lvl, port, label), file=sys.stderr)
            return None
        raise


async def _serve_forever_until_ctrlc():
    """Giu tool song o serve mode (poll non-blocking de van bat duoc Ctrl+C)."""
    while True:
        await asyncio.sleep(0.5)


def _launch_browser(cfg, cli, proxy_url):
    """Launch browser tro vao proxy_url. Tra ve (proc, created_profile).

    created_profile chi khac None khi thu muc profile la tam do tool tao (de cleanup
    tu xoa); neu config/CLI chi dinh profile thi giu nguyen (khong xoa).
    """
    btype = cli.browser or cfg["browser"]["type"]
    incognito = cfg["browser"]["incognito"]
    if cli.incognito:
        incognito = True
    if cli.no_incognito:
        incognito = False
    proc, profile_dir = browser.launch(
        browser=btype,
        proxy=proxy_url,
        profile_dir=cli.profile_dir or cfg["browser"]["profile_dir"],
        browser_path=cfg["browser"]["path"],
        start_url=cli.url,
        incognito=incognito,
    )
    created_profile = None
    if not (cli.profile_dir or cfg["browser"]["profile_dir"]):
        created_profile = profile_dir
    return proc, created_profile


async def run(cfg, cli):
    serve = getattr(cli, "serve", False)
    wifi_ip = resolve_wifi_ip(cfg, cli.wifi_ip)

    listen_host = cfg["proxy"]["listen_host"]
    socks_port = cfg["proxy"]["listen_port"]
    http_port = cfg["proxy"]["http_port"]
    socks_url = "socks5://%s:%d" % (listen_host, socks_port)
    http_url = "http://%s:%d" % (listen_host, http_port)

    # Khoi tao truoc try de finally khong NameError khi loi som.
    metric_iface = None
    servers = []
    proc = None
    created_profile = None
    monitor = None
    rc = 0
    # IP Wi-Fi hien tai giu trong 'state'; ca 2 proxy doc qua callable -> khi Wi-Fi
    # roi/doi IP, monitor cap nhat o day la proxy dung IP moi ngay (khong restart).
    state = {"wifi_ip": wifi_ip}
    bind_cb = lambda: state["wifi_ip"]

    try:
        # Ep LAN/cong ty thanh default route (chi proxy moi di Wi-Fi). Nam trong try
        # -> finally luon restore metric du buoc sau co loi.
        metric_iface = _apply_lan_default(cfg)
        lan_ip = netdetect.find_lan_ip()

        print("-" * 56)
        print("  LAN  IP : %s  (mac dinh cho moi app khac = mang cong ty)" % (lan_ip or "?"))
        print("  Wi-Fi IP: %s  (proxy bind outbound vao day = mang CUS)" % wifi_ip)
        print("-" * 56)

        # SOCKS5: browser path phu thuoc -> fatal ca 2 mode.
        s = await _start_listener(run_proxy, listen_host, socks_port, bind_cb, "SOCKS5", fatal=True)
        if s is None:
            return 1  # finally van chay -> metric duoc restore
        servers.append(s)

        # HTTP CONNECT: fatal o serve mode; o browser mode chi best-effort (cong ban
        # -> canh bao roi tiep, KHONG lam hong run browser cu).
        h = await _start_listener(run_http_proxy, listen_host, http_port, bind_cb, "HTTP", fatal=serve)
        if h is None and serve:
            return 1
        if h is not None:
            servers.append(h)

        # Giam sat Wi-Fi song song: tu noi lai + cap nhat IP cho ca 2 proxy khi rot.
        monitor = asyncio.create_task(_monitor_wifi(cfg, state, metric_iface))

        if serve:
            print("[coord] proxy chay: SOCKS5 %s (browser) | HTTP %s (CLI) -> bind %s"
                  % (socks_url, http_url, wifi_ip))
            print("[coord] mo CUST shell/tool: .venv/Scripts/python.exe cust.py shell")
            print("[coord] dang chay (serve). Ctrl+C de dung va don sach.")
            await _serve_forever_until_ctrlc()
        else:
            if h is not None:
                print("[coord] proxy chay: SOCKS5 %s (browser) | HTTP %s (CLI) -> bind %s"
                      % (socks_url, http_url, wifi_ip))
            else:
                print("[coord] proxy chay: SOCKS5 %s -> bind %s (HTTP proxy KHONG bat duoc)"
                      % (socks_url, wifi_ip))
            proc, created_profile = _launch_browser(cfg, cli, socks_url)
            print("[coord] dang chay. Dong browser hoac Ctrl+C de ket thuc va don sach.")
            await _wait_browser(proc)
            print("[coord] browser da dong.")
    except (KeyboardInterrupt, asyncio.CancelledError):
        print("\n[coord] nhan tin hieu dung...")
    finally:
        if monitor is not None:
            monitor.cancel()
        _cleanup(servers, proc, created_profile, metric_iface)
    return rc


def _cleanup(servers, proc, created_profile, metric_iface=None):
    print("[coord] cleanup: dong browser + dung proxy...")
    # 1. Browser
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except Exception:
                proc.kill()
        except Exception as exc:  # noqa: BLE001
            print("[coord] khong dong duoc browser: %r" % exc)
    # 2. Proxy(s) (SOCKS5 + HTTP; list co the up mot phan)
    for s in servers or []:
        try:
            s.close()
        except Exception:
            pass
    # 3. Profile tam (best-effort; Edge co the giu lock vai giay)
    if created_profile and os.path.isdir(created_profile):
        shutil.rmtree(created_profile, ignore_errors=True)
    # 4. Tra metric Wi-Fi ve nguyen trang (neu da doi)
    if metric_iface:
        ok = netdetect.restore_interface_metric(metric_iface)
        print("[coord] tra metric '%s' ve automatic: %s" % (metric_iface, "OK" if ok else "THAT BAI"))
    print("[coord] xong. May tro ve nguyen trang.")


def _parse_args(argv):
    p = argparse.ArgumentParser(
        description="NetworkCoordinator: 1 browser di Wi-Fi qua SOCKS5, phan con lai giu LAN."
    )
    p.add_argument("--config", default=DEFAULT_CONFIG, help="duong dan config.yaml")
    p.add_argument("--serve", action="store_true",
                   help="chi chay 2 proxy (SOCKS5 + HTTP) + monitor, KHONG mo browser; "
                        "giu den Ctrl+C de browser va cac CUST shell/tool cung attach")
    # Override config (tuy chon):
    p.add_argument("--wifi-ip", default=None, help="ep source IP card Wi-Fi (bo qua connect)")
    p.add_argument("--browser", default=None, choices=["edge", "chrome"])
    p.add_argument("--incognito", action="store_true", help="ep mo an danh (override config)")
    p.add_argument("--no-incognito", action="store_true", help="ep TAT an danh (override config)")
    p.add_argument("--profile-dir", default=None)
    p.add_argument("--url", default="https://api.ipify.org/?format=json",
                   help="URL mo san de doi chieu IP")
    return p.parse_args(argv)


def main(argv=None):
    cli = _parse_args(argv if argv is not None else sys.argv[1:])
    cfg = load_config(cli.config)
    try:
        return asyncio.run(run(cfg, cli))
    except KeyboardInterrupt:
        # Truong hop Ctrl+C lot ra ngoai run() (vd luc dang connect_wifi)
        print("\n[coord] da dung.")
        return 0
    except RuntimeError as exc:
        print("[coord] LOI: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
