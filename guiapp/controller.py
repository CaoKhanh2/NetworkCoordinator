"""Phan "backend" cua GUI: duong dan du an, chay coordinator.run() nen (thread +
asyncio loop rieng), poll trang thai mang, va cau truc du lieu thay the CLI args.

Tach khoi guiapp/app.py (Tkinter widget) de app.py chi con lo dung UI.
"""

import asyncio
import os
import socket
import sys
import threading

from core import coordinator, netdetect

# BASE_DIR la goc du an (thu muc cha cua package guiapp/), khong phai thu muc
# chua file nay - de tim dung .venv/config.yaml/cust.py/browser.py o goc.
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
# stdout/stderr -> queue (de hien trong khung log cua GUI) ma van giu con
# duong ra console that neu co (chay bang python.exe thay vi pythonw.exe).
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
# Chay coordinator.run() trong 1 thread rieng voi asyncio loop cua no. Stop()
# huy task qua call_soon_threadsafe -> coordinator.run() bat CancelledError,
# don dep (finally) roi thoat gon, giong het hanh vi Ctrl+C tren terminal.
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
        self._thread = threading.Thread(target=self._run_thread, args=(cfg, cli), daemon=True)
        self._thread.start()

    def stop(self):
        if self._loop is not None and self._task is not None:
            self._loop.call_soon_threadsafe(self._cancel_task)

    def _cancel_task(self):
        if not self._task.done():
            self._task.cancel()

    def _run_thread(self, cfg, cli):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._task = self._loop.create_task(coordinator.run(cfg, cli))
        try:
            self._loop.run_until_complete(self._task)
        except Exception as exc:  # noqa: BLE001
            self._log_queue.put("[gui] loi khong mong doi trong proxy thread: %r\n" % exc)
        finally:
            self._loop.close()
            self.running = False
            self.mode = None
            self._on_stopped()


# ---------------------------------------------------------------------------
# Cap nhat trang thai (LAN/Wi-Fi IP, SSID, cong proxy, quyen admin) o thread
# rieng vi cac lenh netsh/PowerShell la blocking va co the mat vai tram ms.
# ---------------------------------------------------------------------------

class StatusPoller(threading.Thread):
    def __init__(self, cfg_getter, out_queue, interval=4.0):
        super().__init__(daemon=True)
        self._cfg_getter = cfg_getter
        self._out_queue = out_queue
        self._interval = interval
        self._stop_evt = threading.Event()

    def run(self):
        while not self._stop_evt.is_set():
            cfg = self._cfg_getter()
            try:
                iface = cfg["wifi"]["interface"]
                info = {
                    "lan_ip": netdetect.find_lan_ip(),
                    "wifi_ssid": netdetect.get_current_ssid(iface),
                    "wifi_ip": netdetect.find_wifi_ip(iface),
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
    """Thay the argparse.Namespace ma coordinator.run(cfg, cli) can toi."""

    def __init__(self, serve=False):
        self.serve = serve
        self.wifi_ip = None
        self.browser = None
        self.incognito = False
        self.no_incognito = False
        self.profile_dir = None
        self.url = "https://api.ipify.org/?format=json"
