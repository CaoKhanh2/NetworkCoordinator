"""GUI "backend": project paths, running coordinator.run() in the background (own
thread + asyncio loop), network status polling, and a stand-in for CLI args.

Kept apart from guiapp/app.py so that file only builds the Tkinter UI.
"""

import asyncio
import os
import socket
import sys
import threading
import time

from core import coordinator, netdetect

# BASE_DIR is the repo root (parent of guiapp/), not this file's folder, so
# .venv, config.yaml, cust.py and the core package are found at the root.
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(BASE_DIR, "config.yaml")


def _venv_python():
    cand = os.path.join(BASE_DIR, ".venv", "Scripts", "python.exe")
    return cand if os.path.isfile(cand) else sys.executable


def _port_open(host, port, timeout=1.0):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


# ---------------------------------------------------------------------------
# stdout/stderr -> queue (shown in the GUI log), while still writing to the
# real console if there is one (run with python.exe instead of pythonw.exe).
# ---------------------------------------------------------------------------

class _TeeWriter:
    def __init__(self, q, orig):
        self._q = q
        self._orig = orig

    def write(self, s):
        if s:
            self._q.put(s)
        if self._orig is not None:
            try:
                self._orig.write(s)
            except Exception:
                pass

    def flush(self):
        if self._orig is not None:
            try:
                self._orig.flush()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Runs coordinator.run() in its own thread with its own asyncio loop. stop()
# cancels the task via call_soon_threadsafe -> coordinator.run() catches
# CancelledError, cleans up (finally) and exits, exactly like Ctrl+C in a terminal.
# ---------------------------------------------------------------------------

class ProxyController:
    def __init__(self, log_queue, on_stopped):
        self._log_queue = log_queue
        self._on_stopped = on_stopped
        self._thread = None
        self._loop = None
        self._task = None
        self.running = False
        self.mode = None  # "browser" | "serve"

    def is_running(self):
        return self.running

    def start(self, cfg, cli, mode):
        if self.running:
            return
        self.running = True
        self.mode = mode
        self._stop_requested = False
        self._thread = threading.Thread(target=self._run_thread, args=(cfg, cli), daemon=True)
        self._thread.start()

    def stop(self):
        # Stop right after Start: loop/task may not exist yet -> flag it so _run_thread cancels.
        self._stop_requested = True
        if self._loop is not None and self._task is not None:
            self._loop.call_soon_threadsafe(self._cancel_task)

    def _cancel_task(self):
        if self._task is not None and not self._task.done():
            self._task.cancel()

    def _run_thread(self, cfg, cli):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._task = self._loop.create_task(coordinator.run(cfg, cli))
        if self._stop_requested:
            self._loop.call_soon(self._cancel_task)
        try:
            self._loop.run_until_complete(self._task)
        except Exception as exc:  # noqa: BLE001
            self._log_queue.put("[gui] unexpected error in proxy thread: %r\n" % exc)
        finally:
            try:
                to_cancel = [t for t in asyncio.all_tasks(self._loop) if not t.done()]
                for t in to_cancel:
                    t.cancel()
                if to_cancel:
                    self._loop.run_until_complete(
                        asyncio.gather(*to_cancel, return_exceptions=True)
                    )
                self._loop.run_until_complete(self._loop.shutdown_asyncgens())
            except Exception:
                pass
            finally:
                self._loop.close()
                self._loop = None
                self._task = None
                self.running = False
                self.mode = None
                self._on_stopped()


# ---------------------------------------------------------------------------
# Status updates (LAN/Wi-Fi IP, SSID, proxy ports, Admin) run on their own
# thread because netsh/PowerShell calls block and can take a few hundred ms.
# ---------------------------------------------------------------------------

class StatusPoller(threading.Thread):
    def __init__(self, cfg_getter, out_queue, interval=4.0):
        super().__init__(daemon=True)
        self._cfg_getter = cfg_getter
        self._out_queue = out_queue
        self._interval = interval
        self._stop_evt = threading.Event()

    def run(self):
        route, tick = None, 0
        while not self._stop_evt.is_set():
            cfg = self._cfg_getter()
            try:
                subnet = cfg["routing"]["cus_subnet"]
                # Find-NetRoute runs PowerShell (~0.5 s) -> only query every 3rd round.
                if tick % 3 == 0:
                    route = netdetect.default_route_interface()
                tick += 1
                cus = netdetect.detect_cus(cfg["wifi"]["interface"], cfg["wifi"]["ssid"], subnet)
                corp = netdetect.find_corp_lan(cus["iface"], subnet, cfg["routing"]["lan_interface"])
                info = {
                    "ts": time.time(),
                    "route": route,
                    "cus": cus,  # {"kind": "wifi"|"lan", "iface", "ip", "ssid"}
                    "lan_iface": corp[0] if corp else None,  # None -> single-NIC CUS mode
                    "lan_ip": corp[1] if corp else None,
                    "is_admin": netdetect.is_admin(),
                    "socks_open": _port_open(cfg["proxy"]["listen_host"], cfg["proxy"]["listen_port"]),
                    "http_open": _port_open(cfg["proxy"]["listen_host"], cfg["proxy"]["http_port"]),
                }
            except Exception as exc:  # noqa: BLE001
                info = {"error": repr(exc)}
            self._out_queue.put(info)
            self._stop_evt.wait(self._interval)

    def stop(self):
        self._stop_evt.set()


class SimpleCli:
    """Stand-in for the argparse.Namespace that coordinator.run(cfg, cli) expects."""

    def __init__(self, serve=False):
        self.serve = serve
        self.wifi_ip = None
        self.browser = None
        self.incognito = False
        self.no_incognito = False
        self.profile_dir = None
        self.url = "https://api.ipify.org/?format=json"
