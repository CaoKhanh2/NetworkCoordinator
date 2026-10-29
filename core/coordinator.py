"""coordinator.py - entry point: detect -> proxy -> browser -> cleanup.

Reads config.yaml (all settings in one place), makes sure Wi-Fi is connected,
gets the Wi-Fi adapter's source IP, runs the SOCKS5 proxy bound to that IP,
then opens a browser pointed at the proxy. Waits until the browser closes or
Ctrl+C, then cleans up (kills the browser, stops the proxy).

The proxy is managed in-process, so there is NO risk of two proxies fighting
over a port as when running the proxy by hand. The machine's routing table and
default gateway are never touched.

Run:
  .venv/Scripts/python.exe coordinator.py --config config.yaml

Runtime messages stay ASCII-only (avoids crashing the cp1252 console on Windows).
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
    """Read config.yaml and return a dict with defaults filled in for every key."""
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
    """Return the Wi-Fi adapter's source IP to bind to.

    Priority: --wifi-ip (CLI) > wifi.bind_ip (config) > connect_wifi(ssid).
    connect_wifi turns the radio on if it is Software Off, and creates a
    profile if a password is given.
    """
    iface = cfg["wifi"]["interface"]
    if cli_wifi_ip:
        return cli_wifi_ip
    if cfg["wifi"]["bind_ip"]:
        return cfg["wifi"]["bind_ip"]
    ssid = cfg["wifi"]["ssid"]
    if not ssid:
        raise RuntimeError(
            "No wifi.ssid in config and no --wifi-ip/bind_ip given."
        )
    print("[coord] making sure Wi-Fi '%s' is connected (interface '%s')..." % (ssid, iface))
    return netdetect.connect_wifi(ssid, password=cfg["wifi"]["password"], interface=iface)


async def _wait_browser(proc):
    """Wait for the browser to close (non-blocking poll so Ctrl+C still works)."""
    while proc.poll() is None:
        await asyncio.sleep(0.5)


def _apply_lan_default(cfg):
    """Raise the Wi-Fi metric so the LAN/corporate network becomes the default
    route. Returns the Wi-Fi alias whose metric was changed (so cleanup can
    restore it), or None if nothing was changed."""
    if not cfg["routing"]["prefer_lan_default"]:
        return None
    iface = cfg["wifi"]["interface"]
    lan = cfg["routing"]["lan_interface"]
    metric = cfg["routing"]["wifi_high_metric"]

    if not netdetect.is_admin():
        print(
            "[coord] WARNING: routing.prefer_lan_default is on but there are NO "
            "admin rights -> cannot change the metric. Other apps may still use "
            "Wi-Fi. Rerun the terminal as Administrator to split traffic properly.",
            file=sys.stderr,
        )
        return None

    if netdetect.set_interface_metric(iface, metric):
        cur = netdetect.default_route_interface()
        print("[coord] raised metric '%s'=%d -> current default route: %s"
              % (iface, metric, cur or "?"))
        if cur and lan.lower() not in cur.lower():
            print("[coord] NOTE: default route is not '%s' yet. Increase "
                  "routing.wifi_high_metric in config if needed." % lan)
        return iface
    print("[coord] WARNING: could not set the metric for '%s'." % iface, file=sys.stderr)
    return None


def _check_and_recover_wifi(cfg, state, metric_iface):
    """Sync (runs in a thread). Check Wi-Fi is still on the right SSID with an
    IP; if lost, reconnect and re-assert the metric; if the IP changed, update
    it. Returns a message, or None when nothing changed."""
    ssid = cfg["wifi"]["ssid"]
    iface = cfg["wifi"]["interface"]
    cur_ssid = netdetect.get_current_ssid(iface)
    cur_ip = netdetect.find_wifi_ip(iface)

    if cur_ssid == ssid and cur_ip:
        if cur_ip != state["wifi_ip"]:
            old = state["wifi_ip"]
            state["wifi_ip"] = cur_ip
            return "Wi-Fi IP changed %s -> %s (proxy switched to the new IP)" % (old, cur_ip)
        return None

    # Disconnected (or on a different SSID) -> reconnect.
    new_ip = netdetect.connect_wifi(ssid, password=cfg["wifi"]["password"], interface=iface)
    # Reconnecting can reset the metric -> set it again (if we manage the metric).
    if metric_iface:
        netdetect.set_interface_metric(metric_iface, cfg["routing"]["wifi_high_metric"])
    state["wifi_ip"] = new_ip
    return "Wi-Fi '%s' disconnected -> reconnected, new IP = %s" % (ssid, new_ip)


async def _monitor_wifi(cfg, state, metric_iface, interval=5):
    """Check Wi-Fi periodically; reconnect and update the proxy IP when needed.
    netsh/psutil calls are blocking, so they run in an executor to avoid stalling the proxies."""
    loop = asyncio.get_running_loop()
    while True:
        await asyncio.sleep(interval)
        try:
            msg = await loop.run_in_executor(
                None, _check_and_recover_wifi, cfg, state, metric_iface
            )
            if msg:
                print("[coord] " + msg)
        except Exception as exc:  # noqa: BLE001 - never let the monitor crash the tool
            print("[coord] Wi-Fi monitor error (will retry): %r" % exc)


async def _start_listener(factory, host, port, bind_cb, label, fatal):
    """Start one listener (run_proxy or run_http_proxy).

    Returns the server, or None if the port is busy (EADDRINUSE/10048).
    fatal=True -> caller should return 1; fatal=False -> just warn and continue
    (e.g. the HTTP proxy in browser mode). Other OSErrors still propagate.
    """
    try:
        return await factory(host, port, bind_cb)
    except OSError as exc:
        if exc.errno in (errno.EADDRINUSE, 10048):
            lvl = "ERROR" if fatal else "WARNING"
            print("[coord] %s: port %d (%s) is busy. Close the old running instance, or "
                  "change the port in config.yaml." % (lvl, port, label), file=sys.stderr)
            return None
        raise


async def _serve_forever_until_ctrlc():
    """Keep the tool alive in serve mode (non-blocking poll so Ctrl+C still works)."""
    while True:
        await asyncio.sleep(0.5)


def _launch_browser(cfg, cli, proxy_url):
    """Launch the browser pointed at proxy_url. Returns (proc, created_profile).

    created_profile is only set when the profile directory is a temp one created
    by the tool (so cleanup deletes it); a profile given by config/CLI is kept.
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

    # Initialize before try so finally does not hit NameError on an early failure.
    metric_iface = None
    servers = []
    proc = None
    created_profile = None
    monitor = None
    rc = 0
    # The current Wi-Fi IP lives in 'state'; both proxies read it through a
    # callable -> when Wi-Fi drops/changes IP, the monitor updates it here and
    # the proxies use the new IP immediately (no restart).
    state = {"wifi_ip": wifi_ip}
    bind_cb = lambda: state["wifi_ip"]

    try:
        # Make LAN/corporate the default route (only the proxy uses Wi-Fi).
        # Inside try -> finally always restores the metric even if a later step fails.
        metric_iface = _apply_lan_default(cfg)
        lan_ip = netdetect.find_lan_ip()

        print("-" * 56)
        print("  LAN  IP : %s  (default for all other apps = corporate network)" % (lan_ip or "?"))
        print("  Wi-Fi IP: %s  (proxy binds outbound here = CUS network)" % wifi_ip)
        print("-" * 56)

        # SOCKS5: the browser path depends on it -> fatal in both modes.
        s = await _start_listener(run_proxy, listen_host, socks_port, bind_cb, "SOCKS5", fatal=True)
        if s is None:
            return 1  # finally still runs -> metric is restored
        servers.append(s)

        # HTTP CONNECT: fatal in serve mode; best-effort in browser mode (busy
        # port -> warn and continue, do NOT break the old browser run).
        h = await _start_listener(run_http_proxy, listen_host, http_port, bind_cb, "HTTP", fatal=serve)
        if h is None and serve:
            return 1
        if h is not None:
            servers.append(h)

        # Monitor Wi-Fi in parallel: reconnect and update the IP for both proxies on drop.
        monitor = asyncio.create_task(_monitor_wifi(cfg, state, metric_iface))

        if serve:
            print("[coord] proxies running: SOCKS5 %s (browser) | HTTP %s (CLI) -> bind %s"
                  % (socks_url, http_url, wifi_ip))
            print("[coord] open a CUST shell/tool: .venv/Scripts/python.exe cust.py shell")
            print("[coord] running (serve). Ctrl+C to stop and clean up.")
            await _serve_forever_until_ctrlc()
        else:
            if h is not None:
                print("[coord] proxies running: SOCKS5 %s (browser) | HTTP %s (CLI) -> bind %s"
                      % (socks_url, http_url, wifi_ip))
            else:
                print("[coord] proxy running: SOCKS5 %s -> bind %s (HTTP proxy could NOT start)"
                      % (socks_url, wifi_ip))
            proc, created_profile = _launch_browser(cfg, cli, socks_url)
            print("[coord] running. Close the browser or press Ctrl+C to exit and clean up.")
            await _wait_browser(proc)
            print("[coord] browser closed.")
    except (KeyboardInterrupt, asyncio.CancelledError):
        print("\n[coord] stop signal received...")
    finally:
        if monitor is not None:
            monitor.cancel()
        _cleanup(servers, proc, created_profile, metric_iface)
    return rc


def _cleanup(servers, proc, created_profile, metric_iface=None):
    print("[coord] cleanup: closing browser + stopping proxies...")
    # 1. Browser
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except Exception:
                proc.kill()
        except Exception as exc:  # noqa: BLE001
            print("[coord] could not close the browser: %r" % exc)
    # 2. Proxies (SOCKS5 + HTTP; the list may be only partly started)
    for s in servers or []:
        try:
            s.close()
        except Exception:
            pass
        writers = getattr(s, "active_writers", None)
        if writers:
            for w in list(writers):
                try:
                    w.close()
                except (OSError, RuntimeError):
                    pass
    # 3. Temp profile (best-effort; Edge may hold a lock for a few seconds)
    if created_profile and os.path.isdir(created_profile):
        shutil.rmtree(created_profile, ignore_errors=True)
    # 4. Restore the Wi-Fi metric (if it was changed)
    if metric_iface:
        ok = netdetect.restore_interface_metric(metric_iface)
        print("[coord] restore metric '%s' to automatic: %s" % (metric_iface, "OK" if ok else "FAILED"))
    print("[coord] done. Machine is back to its original state.")


def _parse_args(argv):
    p = argparse.ArgumentParser(
        description="NetworkCoordinator: one browser goes over Wi-Fi via SOCKS5, everything else stays on LAN."
    )
    p.add_argument("--config", default=DEFAULT_CONFIG, help="path to config.yaml")
    p.add_argument("--serve", action="store_true",
                   help="only run both proxies (SOCKS5 + HTTP) + monitor, do NOT open a browser; "
                        "keeps running until Ctrl+C so browsers and CUST shells/tools can attach")
    # Config overrides (optional):
    p.add_argument("--wifi-ip", default=None, help="force the Wi-Fi source IP (skip connecting)")
    p.add_argument("--browser", default=None, choices=["edge", "chrome"])
    p.add_argument("--incognito", action="store_true", help="force private mode (overrides config)")
    p.add_argument("--no-incognito", action="store_true", help="force private mode OFF (overrides config)")
    p.add_argument("--profile-dir", default=None)
    p.add_argument("--url", default="https://api.ipify.org/?format=json",
                   help="URL to open first, to verify the IP")
    return p.parse_args(argv)


def main(argv=None):
    cli = _parse_args(argv if argv is not None else sys.argv[1:])
    cfg = load_config(cli.config)
    try:
        return asyncio.run(run(cfg, cli))
    except KeyboardInterrupt:
        # Ctrl+C that escapes run() (e.g. during connect_wifi)
        print("\n[coord] stopped.")
        return 0
    except RuntimeError as exc:
        print("[coord] ERROR: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
