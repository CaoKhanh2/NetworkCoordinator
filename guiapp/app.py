"""guiapp/app.py - the main NetworkCoordinator Tkinter window.

Wraps core.coordinator (SOCKS5 + HTTP proxies) and core.cust (tools launched
through the HTTP proxy). Layout, top to bottom:
  - Status band: a one-line headline ("safe to launch tools via CUS?") plus
    facts: LAN/Wi-Fi IP, SSID, default route, proxy ports, Admin, egress.
  - Proxies row: "Start serve mode" (primary), Stop, "Start with browser"
    (secondary; its browser window is tied to the proxies' lifetime), Settings.
  - "Launch via CUS" row: Browser / Incognito (each an independent
    `python -m core.browser` process), CUST shell, Claude, Codex.
  - Collapsible Settings: a few config.yaml fields.
  - Tabbed area: the Log, plus one tab per browser opened from the GUI.

Start does NOT ask for Admin: without it the proxies still work, only
routing.prefer_lan_default is skipped (a warning is shown). A separate
"Relaunch as Admin" button appears when the window is not elevated.

Paths, ProxyController, StatusPoller and SimpleCli live in guiapp/controller.py;
config.yaml editing lives in guiapp/config_editor.py. Tkinter ships with Python,
so no extra packages are needed (nothing to fetch through SSL inspection).

Run via the root entry point, not this file:
  .venv/Scripts/pythonw.exe gui.py   (recommended, no console)
  .venv/Scripts/python.exe gui.py    (keeps a console for extra log output)
"""

import ctypes
import os
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import font as tkfont
from tkinter import messagebox, scrolledtext, ttk

from core import coordinator, netdetect

from .config_editor import save_quick_config
from .controller import BASE_DIR, CONFIG_PATH, ProxyController, SimpleCli, StatusPoller, _TeeWriter, _venv_python

# Status colors, all >= 4.5:1 contrast on the ttk #f0f0f0 background.
OK = "#0a7d00"
WARN = "#9a4f00"
MUTED = "#555555"


def _reason(exc):
    """Readable error reason (not a repr): 'File not found' instead of FileNotFoundError(2, ...)."""
    return getattr(exc, "strerror", None) or str(exc) or type(exc).__name__


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("NetworkCoordinator")
        self.geometry("760x680")
        self.minsize(680, 620)

        self._log_queue = queue.Queue()
        self._status_queue = queue.Queue()
        self._proc_queue = queue.Queue()
        self._proc_texts = {}

        sys.stdout = _TeeWriter(self._log_queue, sys.stdout)
        sys.stderr = _TeeWriter(self._log_queue, sys.stderr)

        try:
            self.cfg = coordinator.load_config(CONFIG_PATH)
        except Exception as exc:  # noqa: BLE001
            # pythonw has no console -> without this dialog the GUI would vanish silently.
            self.withdraw()
            messagebox.showerror("NetworkCoordinator", "Could not read %s:\n%s" % (CONFIG_PATH, _reason(exc)))
            raise SystemExit(1)
        self.controller = ProxyController(self._log_queue, self._on_controller_stopped)
        self._after_stop = None  # what to do once the proxies have stopped (quit / relaunch as Admin)
        self._ports_open = False  # proxy ports are open (possibly held by another process)
        self._stopping = False
        self._stopped_at = 0.0
        self._egress_busy = False

        self._build_ui()
        self._load_config_into_fields()

        self.status_poller = StatusPoller(lambda: self.cfg, self._status_queue)
        self.status_poller.start()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(150, self._poll_queues)
        self._refresh_controls()

    # -- UI construction ---------------------------------------------------

    def _build_ui(self):
        # Reading order: status (safe to launch tools yet?) -> start/stop proxies ->
        # launch tools via CUS -> (Settings, hidden by default) -> Log + browser output.
        style = ttk.Style(self)
        head_font = tkfont.nametofont("TkDefaultFont").copy()
        head_font.configure(size=head_font.cget("size") + 3, weight="bold")
        style.configure("Headline.TLabel", font=head_font)
        style.configure("Key.TLabel", foreground=MUTED)

        # -- Status band --------------------------------------------------------
        status = ttk.Frame(self, padding=(12, 12, 12, 8))
        status.pack(fill="x")
        self.lbl_headline = ttk.Label(status, text="Checking network...", style="Headline.TLabel", wraplength=640)
        self.lbl_headline.grid(row=0, column=0, columnspan=5, sticky="w", pady=(0, 8))

        def fact(row, col, key):
            ttk.Label(status, text=key, style="Key.TLabel").grid(row=row, column=col, sticky="w", padx=(0, 8), pady=1)
            val = ttk.Label(status, text="...", wraplength=170)
            val.grid(row=row, column=col + 1, sticky="w", padx=(0, 16), pady=1)
            return val

        self.lbl_lan = fact(1, 0, "LAN IP")
        self.lbl_wifi_ip = fact(1, 2, "Wi-Fi IP")
        self.lbl_ssid = fact(2, 0, "Wi-Fi SSID")
        self.lbl_route = fact(2, 2, "Default route")
        self.lbl_socks = fact(3, 0, "SOCKS5 (%d)" % self.cfg["proxy"]["listen_port"])
        self.lbl_http = fact(3, 2, "HTTP proxy (%d)" % self.cfg["proxy"]["http_port"])
        self.lbl_admin = fact(4, 0, "Admin")
        self.btn_admin = ttk.Button(status, text="Relaunch as Admin", command=self._relaunch_as_admin)
        self.btn_admin.grid(row=4, column=4, sticky="e", pady=1)
        self.btn_admin.grid_remove()  # shown only when the window is NOT Admin
        self.lbl_egress = fact(5, 0, "Egress")
        self.lbl_egress.grid_configure(columnspan=3)
        self.lbl_egress.config(text="not checked", wraplength=420)
        self.btn_cust_check = ttk.Button(status, text="Check egress", command=self._check_egress)
        self.btn_cust_check.grid(row=5, column=4, sticky="e", pady=1)
        self.lbl_warn = ttk.Label(status, text="", foreground=WARN, wraplength=600)
        self.lbl_warn.grid(row=6, column=0, columnspan=5, sticky="w", pady=(6, 0))
        self.lbl_warn.grid_remove()
        status.columnconfigure(4, weight=1)

        ttk.Separator(self).pack(fill="x")

        # -- Proxies: serve is the primary action; browser mode is secondary ----
        ctrl = ttk.Frame(self, padding=(12, 12, 12, 4))
        ctrl.pack(fill="x")
        self.btn_start_serve = ttk.Button(
            ctrl, text="Start serve mode", default="active", command=lambda: self._start(mode="serve")
        )
        self.btn_start_serve.pack(side="left")
        self.btn_stop = ttk.Button(ctrl, text="Stop", command=self._stop)
        self.btn_stop.pack(side="left", padx=(8, 0))
        self.lbl_run_status = ttk.Label(ctrl, text="Stopped.")
        self.lbl_run_status.pack(side="left", padx=(12, 0))
        self.btn_settings = ttk.Button(ctrl, text="Settings", width=13, command=self._toggle_settings)
        self.btn_settings.pack(side="right")
        self.btn_start_browser = ttk.Button(
            ctrl, text="Start with browser", command=lambda: self._start(mode="browser")
        )
        self.btn_start_browser.pack(side="right", padx=(0, 8))

        # -- Launch via CUS ----------------------------------------------------
        launch = ttk.Frame(self, padding=(12, 4, 12, 12))
        launch.pack(fill="x")
        ttk.Label(launch, text="Launch via CUS", style="Key.TLabel").pack(side="left", padx=(0, 12))
        self.btn_browser_normal = ttk.Button(launch, text="Browser", command=lambda: self._open_browser(incognito=False))
        self.btn_browser_normal.pack(side="left")
        self.btn_browser_incognito = ttk.Button(launch, text="Incognito", command=lambda: self._open_browser(incognito=True))
        self.btn_browser_incognito.pack(side="left", padx=(4, 0))
        self.btn_cust_shell = ttk.Button(launch, text="CUST shell", command=lambda: self._open_console("shell"))
        self.btn_cust_shell.pack(side="left", padx=(16, 0))
        self.btn_cust_claude = ttk.Button(launch, text="Claude", command=lambda: self._open_console("claude"))
        self.btn_cust_claude.pack(side="left", padx=(4, 0))
        self.btn_cust_codex = ttk.Button(launch, text="Codex", command=lambda: self._open_console("codex"))
        self.btn_cust_codex.pack(side="left", padx=(4, 0))

        # -- Settings (hidden by default, rarely changed) -----------------------
        self.settings_frame = cfg_frame = ttk.LabelFrame(self, text="Settings", padding=(8, 4, 8, 8))
        cell = {"sticky": "w", "padx": 4, "pady": 4}

        ttk.Label(cfg_frame, text="SSID", style="Key.TLabel").grid(row=0, column=0, **cell)
        self.var_ssid = tk.StringVar()
        ent_ssid = ttk.Entry(cfg_frame, textvariable=self.var_ssid, width=24)
        ent_ssid.grid(row=0, column=1, **cell)

        ttk.Label(cfg_frame, text="Wi-Fi password", style="Key.TLabel").grid(row=0, column=2, **cell)
        self.var_password = tk.StringVar()
        ent_pw = ttk.Entry(cfg_frame, textvariable=self.var_password, width=20, show="*")
        ent_pw.grid(row=0, column=3, **cell)
        for ent in (ent_ssid, ent_pw):
            ent.bind("<Return>", lambda _e: self._save_config())

        ttk.Label(cfg_frame, text="Browser", style="Key.TLabel").grid(row=1, column=0, **cell)
        self.var_browser = tk.StringVar()
        ttk.Combobox(cfg_frame, textvariable=self.var_browser, values=["chrome", "edge"], width=10, state="readonly").grid(
            row=1, column=1, **cell
        )

        self.var_incognito = tk.BooleanVar()
        ttk.Checkbutton(cfg_frame, text="Incognito (browser mode)", variable=self.var_incognito).grid(
            row=1, column=2, **cell
        )

        self.var_prefer_lan = tk.BooleanVar()
        ttk.Checkbutton(cfg_frame, text="Keep LAN default (Admin)", variable=self.var_prefer_lan).grid(
            row=1, column=3, **cell
        )

        ttk.Button(cfg_frame, text="Save", command=self._save_config).grid(row=0, column=4, padx=(8, 0), sticky="e")
        self.lbl_saved = ttk.Label(cfg_frame, text="", style="Key.TLabel")
        self.lbl_saved.grid(row=1, column=4, padx=(8, 0), sticky="e")
        cfg_frame.columnconfigure(4, weight=1)

        # -- Log + one tab per open browser, in a shared notebook ---------------
        self.proc_notebook = ttk.Notebook(self)
        self.proc_notebook.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.log_text = scrolledtext.ScrolledText(self.proc_notebook, height=8, font=("Consolas", 9), state="disabled")
        self.proc_notebook.add(self.log_text, text="Log")

    def _toggle_settings(self):
        if self.settings_frame.winfo_ismapped():
            self.settings_frame.pack_forget()
            self.btn_settings.config(text="Settings")
        else:
            self.settings_frame.pack(fill="x", padx=12, pady=(0, 12), before=self.proc_notebook)
            self.btn_settings.config(text="Hide settings")

    def _load_config_into_fields(self):
        self.var_ssid.set(self.cfg["wifi"]["ssid"])
        self.var_password.set(self.cfg["wifi"]["password"])
        self.var_browser.set(self.cfg["browser"]["type"])
        self.var_incognito.set(self.cfg["browser"]["incognito"])
        self.var_prefer_lan.set(self.cfg["routing"]["prefer_lan_default"])

    # -- Config actions ------------------------------------------------------

    def _save_config(self):
        if not self.var_ssid.get().strip():
            self.lbl_saved.config(text="SSID is empty", foreground=WARN)
            if not self.settings_frame.winfo_ismapped():
                self._toggle_settings()
            return False
        try:
            save_quick_config(
                CONFIG_PATH,
                ssid=self.var_ssid.get().strip(),
                password=self.var_password.get(),
                browser_type=self.var_browser.get() or "chrome",
                incognito=bool(self.var_incognito.get()),
                prefer_lan_default=bool(self.var_prefer_lan.get()),
            )
            self.cfg = coordinator.load_config(CONFIG_PATH)
            self._append_log("[gui] saved config.yaml.\n")
            self.lbl_saved.config(text="Saved %s" % time.strftime("%H:%M"), foreground=MUTED)
            return True
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Settings not saved", "Could not write config.yaml:\n%s" % _reason(exc))
            return False

    def _relaunch_as_admin(self):
        if netdetect.is_admin():
            messagebox.showinfo("Relaunch as Admin", "This window is already running as Admin.")
            return
        if self.controller.is_running():
            # os._exit skips cleanup -> stop the proxies (restore the metric) first.
            if not messagebox.askyesno(
                "Relaunch as Admin",
                "Proxies are running. Stop them, clean up, and reopen the GUI as Admin?",
            ):
                return
            self._after_stop = self._do_relaunch
            self._stop()
            return
        if messagebox.askyesno("Relaunch as Admin", "Open a new GUI window as Admin and close this one?"):
            self._do_relaunch()

    def _do_relaunch(self):
        self._after_stop = None
        script = os.path.join(BASE_DIR, "gui.py")  # root entry point (not this file)
        pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        exe = pythonw if os.path.exists(pythonw) else sys.executable
        try:
            # ShellExecuteW returns <= 32 on failure, including when the user clicks "No" on UAC.
            rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, '"%s"' % script, BASE_DIR, 0)
        except Exception as exc:  # noqa: BLE001
            rc, reason = 0, _reason(exc)
        else:
            reason = "UAC prompt was declined" if rc == 5 else "ShellExecute error %d" % rc
        if rc <= 32:
            messagebox.showerror("Relaunch as Admin", "Did not relaunch (%s). This window stays open." % reason)
            return
        self.status_poller.stop()
        os._exit(0)

    # -- Start/stop proxy -----------------------------------------------------

    def _start(self, mode):
        if self.controller.is_running() or self._ports_open:
            return
        if not self._save_config():  # proxies must run with the settings shown in the form
            return
        cli = SimpleCli(serve=(mode == "serve"))
        self.controller.start(self.cfg, cli, mode)
        self._refresh_controls()

    def _stop(self):
        if not self.controller.is_running():
            return
        self._stopping = True
        self.controller.stop()
        self._refresh_controls()

    def _on_controller_stopped(self):
        # Called from a background thread -> touch Tk only via after() (thread-safe).
        try:
            self.after(0, self._after_stopped)
        except (RuntimeError, tk.TclError):
            pass  # window already closed (e.g. the 10 s cleanup wait expired)

    def _after_stopped(self):
        # Ports just closed; don't wait for the poller (up to 4 s) -> avoids a false "another process".
        self._ports_open = False
        self._stopping = False
        self._stopped_at = time.time()
        self._refresh_controls()
        if self._after_stop:
            self._after_stop()

    def _refresh_controls(self):
        running = self.controller.is_running()
        external = self._ports_open and not running  # e.g. coordinator.py --serve in another terminal
        can_launch = running or external
        start_state = "disabled" if can_launch else "normal"
        self.btn_start_browser.config(state=start_state)
        self.btn_start_serve.config(state=start_state)
        self.btn_stop.config(state="normal" if running else "disabled")
        for b in (
            self.btn_browser_normal, self.btn_browser_incognito,
            self.btn_cust_shell, self.btn_cust_claude, self.btn_cust_codex,
        ):
            b.config(state="normal" if can_launch else "disabled")
        if not self._egress_busy:
            self.btn_cust_check.config(state="normal" if can_launch else "disabled")
        if running:
            if self._stopping:
                self.lbl_run_status.config(text="Stopping and cleaning up...")
            elif self._ports_open:
                self.lbl_run_status.config(text="Running in %s mode." % self.controller.mode)
            else:
                self.lbl_run_status.config(text="Starting %s mode..." % self.controller.mode)
        elif external:
            self.lbl_run_status.config(text="Proxies run in another process; stop them there.")
        else:
            self.lbl_run_status.config(text="Stopped.")

    # -- Independent browsers ----------------------------------------------------

    def _open_browser(self, incognito):
        """Start an independent `python -m core.browser` process, not tied to the
        GUI's proxy lifecycle (closing its tab does NOT stop the proxies), so it
        runs alongside CUST shell/Claude/Codex. Uses the configured SOCKS5 port and
        browser type. core.browser only prints a few log lines and waits for the
        Chrome/Edge window to close (no keyboard input), so its output fits in a
        GUI tab instead of a separate console."""
        py = _venv_python()
        btype = self.cfg["browser"]["type"]
        socks_url = "socks5://%s:%d" % (self.cfg["proxy"]["listen_host"], self.cfg["proxy"]["listen_port"])
        args = [py, "-m", "core.browser", "--browser", btype, "--proxy", socks_url]
        if incognito:
            args.append("--incognito")
        else:
            # Fixed profile (not temp) -> keeps sign-in sessions between
            # opening/closing the normal CUS browser.
            profile_dir = os.path.join(BASE_DIR, ".cus-profiles", btype)
            os.makedirs(profile_dir, exist_ok=True)
            args += ["--profile-dir", profile_dir]
        title = "%s%s" % (btype, " (incognito)" if incognito else "")
        try:
            proc = subprocess.Popen(
                args, cwd=BASE_DIR, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Browser not opened", "Could not start the browser:\n%s" % _reason(exc))
            return
        self._add_proc_tab(title, proc)

    def _add_proc_tab(self, title, proc):
        frame = ttk.Frame(self.proc_notebook)
        text = scrolledtext.ScrolledText(frame, height=8, font=("Consolas", 9), state="disabled")
        text.pack(fill="both", expand=True, side="top")
        ttk.Button(frame, text="Close tab (browser window stays open)", command=lambda: self._close_proc_tab(frame, proc)).pack(
            side="bottom", pady=2
        )
        self.proc_notebook.add(frame, text=title)
        self.proc_notebook.select(frame)
        self._proc_texts[frame] = text
        threading.Thread(target=self._read_proc_output, args=(frame, proc), daemon=True).start()

    def _read_proc_output(self, frame, proc):
        for line in proc.stdout:
            self._proc_queue.put((frame, line))
        proc.wait()
        self._proc_queue.put((frame, "[gui] browser exited (code %s)\n" % proc.returncode))

    def _close_proc_tab(self, frame, proc):
        if proc.poll() is None:
            proc.terminate()
        self.proc_notebook.forget(frame)
        self._proc_texts.pop(frame, None)

    # -- CUST tools ------------------------------------------------------------

    def _open_console(self, app):
        py = _venv_python()
        try:
            subprocess.Popen(
                [py, os.path.join(BASE_DIR, "cust.py"), app],
                cwd=BASE_DIR,
                creationflags=subprocess.CREATE_NEW_CONSOLE,
            )
            self._append_log("[gui] opened console: cust.py %s\n" % app)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Console not opened", "Could not start cust.py %s:\n%s" % (app, _reason(exc)))

    def _check_egress(self):
        if self._egress_busy:
            return
        self._egress_busy = True
        self.btn_cust_check.config(state="disabled")
        self.lbl_egress.config(text="checking...", foreground=MUTED)
        self._append_log("[gui] checking egress through the CUS proxy...\n")
        threading.Thread(target=self._run_check_egress_thread, daemon=True).start()

    def _run_check_egress_thread(self):
        py = _venv_python()
        try:
            proc = subprocess.run(
                [py, os.path.join(BASE_DIR, "cust.py"), "check"],
                cwd=BASE_DIR, capture_output=True, text=True, timeout=25,
            )
            out = (proc.stdout or "") + (proc.stderr or "")
            self._log_queue.put(out if out.endswith("\n") else out + "\n")
            ip = re.search(r'"ip"\s*:\s*"([^"]+)"', out)
            if proc.returncode == 0:
                egress = ("OK, public IP %s at %s" % (ip.group(1) if ip else "?", time.strftime("%H:%M")), OK)
            else:
                egress = ("failed at %s, see Log" % time.strftime("%H:%M"), WARN)
        except subprocess.TimeoutExpired:
            self._log_queue.put("[gui] egress check timed out after 25 s.\n")
            egress = ("timed out at %s (no answer in 25 s)" % time.strftime("%H:%M"), WARN)
        except Exception as exc:  # noqa: BLE001
            self._log_queue.put("[gui] egress check failed: %s\n" % _reason(exc))
            egress = ("failed at %s, see Log" % time.strftime("%H:%M"), WARN)
        self._status_queue.put({"egress": egress})

    # -- Polling (log + status) -------------------------------------------------

    def _poll_queues(self):
        while not self._log_queue.empty():
            self._append_log(self._log_queue.get_nowait())
        while not self._status_queue.empty():
            self._apply_status(self._status_queue.get_nowait())
        while not self._proc_queue.empty():
            frame, line = self._proc_queue.get_nowait()
            text = self._proc_texts.get(frame)
            if text is not None:
                text.config(state="normal")
                text.insert("end", line)
                text.see("end")
                text.config(state="disabled")
        self.after(150, self._poll_queues)

    def _append_log(self, text):
        self.log_text.config(state="normal")
        self.log_text.insert("end", text)
        self.log_text.see("end")
        self.log_text.config(state="disabled")

    def _apply_status(self, info):
        if "egress" in info:
            text, color = info["egress"]
            self.lbl_egress.config(text=text, foreground=color)
            self._egress_busy = False
            self._refresh_controls()
            return
        if info.get("ts", 0) < self._stopped_at:
            return  # sampled before the proxies stopped -> "open" ports are stale
        if "error" in info:
            # Keep the old values but say clearly they are no longer updating.
            self.lbl_headline.config(text="Status unavailable, retrying", foreground=WARN)
            self.lbl_warn.config(text="Status check failed: %s" % info["error"])
            self.lbl_warn.grid()
            return
        ports_open = info["socks_open"] or info["http_open"]
        if ports_open != self._ports_open:
            self._ports_open = ports_open
            self._refresh_controls()
        wifi_iface = self.cfg["wifi"]["interface"]
        self.lbl_lan.config(text=info["lan_ip"] or "?")
        self.lbl_wifi_ip.config(text=info["wifi_ip"] or "no IP", foreground=("" if info["wifi_ip"] else WARN))
        cur_ssid = info["wifi_ssid"]
        expect_ssid = self.cfg["wifi"]["ssid"]
        ok_ssid = bool(cur_ssid) and cur_ssid == expect_ssid
        if not cur_ssid:
            ssid_text = "not connected"
        elif ok_ssid:
            ssid_text = cur_ssid
        else:
            ssid_text = "%s (expected %s)" % (cur_ssid, expect_ssid)
        self.lbl_ssid.config(text=ssid_text, foreground=(OK if ok_ssid else WARN))
        route = info.get("route")
        route_on_wifi = bool(route) and route == wifi_iface
        self.lbl_route.config(
            text=("%s (CUS adapter)" % route) if route_on_wifi else (route or "?"),
            foreground=(WARN if route_on_wifi else ""),
        )
        self.lbl_admin.config(text="yes" if info["is_admin"] else "no")
        if info["is_admin"]:
            self.btn_admin.grid_remove()
        else:
            self.btn_admin.grid()
        self.lbl_socks.config(
            text="running" if info["socks_open"] else "stopped",
            foreground=(OK if info["socks_open"] else MUTED),
        )
        self.lbl_http.config(
            text="running" if info["http_open"] else "stopped",
            foreground=(OK if info["http_open"] else MUTED),
        )
        headline, color = self._headline(info, ok_ssid, route_on_wifi)
        self.lbl_headline.config(text=headline, foreground=color)
        if self.cfg["routing"]["prefer_lan_default"] and not info["is_admin"]:
            self.lbl_warn.config(
                text="'Keep LAN default' is on, but this window is not Admin. "
                     "The metric will not change, so other apps may leave via CUS Wi-Fi. Relaunch as Admin to fix."
            )
            self.lbl_warn.grid()
        else:
            self.lbl_warn.grid_remove()

    def _headline(self, info, ok_ssid, route_on_wifi):
        """One-line answer to 'is it safe to launch tools via CUS right now?'."""
        socks, http = info["socks_open"], info["http_open"]
        if not (socks or http):
            return "Proxies stopped", MUTED
        if not (socks and http):
            return "Only one proxy is listening", WARN
        if not info["wifi_ip"] or not ok_ssid:
            return "Proxies up, but Wi-Fi is not on %s" % self.cfg["wifi"]["ssid"], WARN
        if route_on_wifi:
            return "Ready, but other apps also default to Wi-Fi", WARN
        return "Ready: launched tools leave via CUS", OK

    # -- Close ---------------------------------------------------------------

    def _on_close(self):
        if self._after_stop == self._finish_close:
            return  # already stopping in order to quit
        if self.controller.is_running():
            if not messagebox.askyesno("Quit NetworkCoordinator", "Proxies are running. Stop them, clean up, and quit?"):
                return
            self._after_stop = self._finish_close
            self._stop()
            self.after(10000, self._close_timeout)
        else:
            self._finish_close()

    def _close_timeout(self):
        if self.controller.is_running():
            messagebox.showwarning(
                "Quit NetworkCoordinator",
                "Cleanup did not finish within 10 s. The Wi-Fi metric may still be raised. "
                "Restore it in an Admin PowerShell:\n\n"
                "Set-NetIPInterface -InterfaceAlias '%s' -AutomaticMetric Enabled" % self.cfg["wifi"]["interface"],
            )
            self._finish_close()

    def _finish_close(self):
        self._after_stop = None
        self.status_poller.stop()
        self.destroy()


def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
