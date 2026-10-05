"""guiapp/app.py - cua so Tkinter chinh cua NetworkCoordinator.

Bao boc core.coordinator (proxy SOCKS5+HTTP, browser/serve mode) va core.cust
(mo CUST shell/app di qua HTTP proxy) trong 1 cua so desktop: nut bam
Start/Stop, trang thai LAN/Wi-Fi IP + proxy live, sua nhanh vai truong
config.yaml, nut mo trinh duyet thuong/an danh CHAY SONG SONG voi CUST shell /
claude / codex (moi nut mo 1 cua so browser.py doc lap, khong gan vong doi voi
proxy cua GUI), va nut mo CUST shell / chay claude / chay codex / kiem tra
egress.

Khuyen dung dung che do "Serve" (chi chay 2 proxy, khong tu mo browser) khi
muon vua mo trinh duyet vua chay claude/codex song song: che do "mo browser" o
tren chi mo 1 cua so browser GAN LIEN vong doi proxy - dong no la dung proxy
luon, anh huong ca claude/codex dang chay nho HTTP proxy.

Phan "backend" (duong dan, ProxyController, StatusPoller, SimpleCli) nam o
guiapp/controller.py; phan sua config.yaml nam o guiapp/config_editor.py. File
nay chi dung lo xay UI va noi cac phan do lai voi nhau.

Dung Tkinter (co san trong Python, khong can cai them goi -> khong dung phai
SSL inspection cua mang cong ty). GUI KHONG tu xin quyen Admin khi Start (giong
coordinator.py: neu thieu Admin thi chi canh bao, van chay duoc SOCKS/HTTP
proxy, chi la routing.prefer_lan_default se khong ap dung duoc). Co nut rieng
de chay lai voi quyen Admin neu muon.

Chay qua file goc o thu muc du an (khong chay truc tiep file nay):
  .venv/Scripts/pythonw.exe gui.py   (khuyen dung, khong hien console rieng)
  .venv/Scripts/python.exe gui.py    (giu console de xem thêm log song song)
"""

import ctypes
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk

from core import coordinator, netdetect

from .config_editor import save_quick_config
from .controller import BASE_DIR, CONFIG_PATH, ProxyController, SimpleCli, StatusPoller, _TeeWriter, _venv_python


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

        self.cfg = coordinator.load_config(CONFIG_PATH)
        self.controller = ProxyController(self._log_queue, self._on_controller_stopped)
        self._closing = False

        self._build_ui()
        self._load_config_into_fields()

        self.status_poller = StatusPoller(lambda: self.cfg, self._status_queue)
        self.status_poller.start()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(150, self._poll_queues)
        self._refresh_controls()

    # -- UI construction ---------------------------------------------------

    def _build_ui(self):
        pad = {"padx": 8, "pady": 4}

        status_frame = ttk.LabelFrame(self, text="Trang thai")
        status_frame.pack(fill="x", **pad)

        self.lbl_lan = ttk.Label(status_frame, text="LAN IP: ...")
        self.lbl_lan.grid(row=0, column=0, sticky="w", padx=6, pady=2)
        self.lbl_wifi_ip = ttk.Label(status_frame, text="Wi-Fi IP: ...")
        self.lbl_wifi_ip.grid(row=0, column=1, sticky="w", padx=6, pady=2)
        self.lbl_ssid = ttk.Label(status_frame, text="Wi-Fi SSID: ...")
        self.lbl_ssid.grid(row=1, column=0, sticky="w", padx=6, pady=2)
        self.lbl_admin = ttk.Label(status_frame, text="Quyen Admin: ...")
        self.lbl_admin.grid(row=1, column=1, sticky="w", padx=6, pady=2)
        self.lbl_socks = ttk.Label(status_frame, text="SOCKS5: ...")
        self.lbl_socks.grid(row=2, column=0, sticky="w", padx=6, pady=2)
        self.lbl_http = ttk.Label(status_frame, text="HTTP proxy: ...")
        self.lbl_http.grid(row=2, column=1, sticky="w", padx=6, pady=2)
        self.lbl_warn = ttk.Label(status_frame, text="", foreground="#b35c00")
        self.lbl_warn.grid(row=3, column=0, columnspan=2, sticky="w", padx=6, pady=(0, 4))

        ttk.Button(status_frame, text="Chay lai voi quyen Admin", command=self._relaunch_as_admin).grid(
            row=0, column=2, rowspan=2, padx=10, pady=2, sticky="e"
        )
        status_frame.columnconfigure(2, weight=1)

        cfg_frame = ttk.LabelFrame(self, text="Cau hinh nhanh")
        cfg_frame.pack(fill="x", **pad)

        ttk.Label(cfg_frame, text="SSID:").grid(row=0, column=0, sticky="w", padx=6, pady=3)
        self.var_ssid = tk.StringVar()
        ttk.Entry(cfg_frame, textvariable=self.var_ssid, width=24).grid(row=0, column=1, sticky="w", padx=6)

        ttk.Label(cfg_frame, text="Mat khau Wi-Fi:").grid(row=0, column=2, sticky="w", padx=6, pady=3)
        self.var_password = tk.StringVar()
        ttk.Entry(cfg_frame, textvariable=self.var_password, width=20, show="*").grid(row=0, column=3, sticky="w", padx=6)

        ttk.Label(cfg_frame, text="Trinh duyet:").grid(row=1, column=0, sticky="w", padx=6, pady=3)
        self.var_browser = tk.StringVar()
        ttk.Combobox(cfg_frame, textvariable=self.var_browser, values=["chrome", "edge"], width=10, state="readonly").grid(
            row=1, column=1, sticky="w", padx=6
        )

        self.var_incognito = tk.BooleanVar()
        ttk.Checkbutton(cfg_frame, text="Che do an danh", variable=self.var_incognito).grid(
            row=1, column=2, sticky="w", padx=6
        )

        self.var_prefer_lan = tk.BooleanVar()
        ttk.Checkbutton(cfg_frame, text="Uu tien LAN mac dinh (can Admin)", variable=self.var_prefer_lan).grid(
            row=1, column=3, sticky="w", padx=6
        )

        ttk.Button(cfg_frame, text="Luu cau hinh", command=self._save_config).grid(
            row=0, column=4, rowspan=2, padx=10, sticky="e"
        )
        cfg_frame.columnconfigure(4, weight=1)

        ctrl_frame = ttk.LabelFrame(self, text="Dieu khien")
        ctrl_frame.pack(fill="x", **pad)

        self.btn_start_browser = ttk.Button(
            ctrl_frame, text="Khoi dong (mo browser)", command=lambda: self._start(mode="browser")
        )
        self.btn_start_browser.pack(side="left", padx=6, pady=6)

        self.btn_start_serve = ttk.Button(
            ctrl_frame, text="Khoi dong (serve - chi CLI)", command=lambda: self._start(mode="serve")
        )
        self.btn_start_serve.pack(side="left", padx=6, pady=6)

        self.btn_stop = ttk.Button(ctrl_frame, text="Dung", command=self._stop)
        self.btn_stop.pack(side="left", padx=6, pady=6)

        self.lbl_run_status = ttk.Label(ctrl_frame, text="Dang dung.")
        self.lbl_run_status.pack(side="left", padx=16)

        browser_frame = ttk.LabelFrame(self, text="Mo trinh duyet song song (can proxy dang chay, khuyen dung che do Serve)")
        browser_frame.pack(fill="x", **pad)

        self.btn_browser_normal = ttk.Button(
            browser_frame, text="Mo trinh duyet (thuong)", command=lambda: self._open_browser(incognito=False)
        )
        self.btn_browser_normal.pack(side="left", padx=6, pady=6)
        self.btn_browser_incognito = ttk.Button(
            browser_frame, text="Mo trinh duyet (an danh)", command=lambda: self._open_browser(incognito=True)
        )
        self.btn_browser_incognito.pack(side="left", padx=6, pady=6)
        ttk.Label(browser_frame, text="(dung trinh duyet chon o 'Cau hinh nhanh'; moi lan bam mo 1 cua so doc lap)").pack(
            side="left", padx=10
        )

        cust_frame = ttk.LabelFrame(self, text="Cong cu CUST (can proxy dang chay)")
        cust_frame.pack(fill="x", **pad)

        self.btn_cust_shell = ttk.Button(cust_frame, text="Mo CUST Shell", command=lambda: self._open_console("shell"))
        self.btn_cust_shell.pack(side="left", padx=6, pady=6)
        self.btn_cust_claude = ttk.Button(cust_frame, text="Chay Claude", command=lambda: self._open_console("claude"))
        self.btn_cust_claude.pack(side="left", padx=6, pady=6)
        self.btn_cust_codex = ttk.Button(cust_frame, text="Chay Codex", command=lambda: self._open_console("codex"))
        self.btn_cust_codex.pack(side="left", padx=6, pady=6)
        self.btn_cust_check = ttk.Button(cust_frame, text="Kiem tra egress", command=self._check_egress)
        self.btn_cust_check.pack(side="left", padx=6, pady=6)

        proc_frame = ttk.LabelFrame(self, text="Trinh duyet dang mo (tab thay vi cua so console rieng)")
        proc_frame.pack(fill="both", **pad)
        self.proc_notebook = ttk.Notebook(proc_frame, height=160)
        self.proc_notebook.pack(fill="both", expand=True, padx=4, pady=4)

        log_frame = ttk.LabelFrame(self, text="Nhat ky")
        log_frame.pack(fill="both", expand=True, **pad)
        self.log_text = scrolledtext.ScrolledText(log_frame, height=14, font=("Consolas", 9), state="disabled")
        self.log_text.pack(fill="both", expand=True, padx=4, pady=4)

    def _load_config_into_fields(self):
        self.var_ssid.set(self.cfg["wifi"]["ssid"])
        self.var_password.set(self.cfg["wifi"]["password"])
        self.var_browser.set(self.cfg["browser"]["type"])
        self.var_incognito.set(self.cfg["browser"]["incognito"])
        self.var_prefer_lan.set(self.cfg["routing"]["prefer_lan_default"])

    # -- Config actions ------------------------------------------------------

    def _save_config(self):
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
            self._append_log("[gui] da luu config.yaml.\n")
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Loi luu cau hinh", str(exc))

    def _relaunch_as_admin(self):
        if netdetect.is_admin():
            messagebox.showinfo("Quyen Admin", "Cua so nay da chay voi quyen Admin roi.")
            return
        if not messagebox.askyesno("Chay lai voi quyen Admin", "Se mo lai GUI (cua so moi) voi quyen Admin va dong cua so hien tai. Tiep tuc?"):
            return
        script = os.path.join(BASE_DIR, "gui.py")  # loi vao goc (khong phai file nay)
        pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        exe = pythonw if os.path.exists(pythonw) else sys.executable
        try:
            ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, '"%s"' % script, BASE_DIR, 0)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Loi", "Khong nang duoc quyen Admin: %r" % exc)
            return
        os._exit(0)

    # -- Start/stop proxy -----------------------------------------------------

    def _start(self, mode):
        if self.controller.is_running():
            return
        self._save_config()  # dam bao proxy dung cau hinh dang hien tren form
        cli = SimpleCli(serve=(mode == "serve"))
        self.controller.start(self.cfg, cli, mode)
        self.lbl_run_status.config(text="Dang khoi dong (%s)..." % mode)
        self._refresh_controls()

    def _stop(self):
        if not self.controller.is_running():
            return
        self.controller.stop()
        self.lbl_run_status.config(text="Dang dung...")
        self._refresh_controls()

    def _on_controller_stopped(self):
        # Goi tu thread nen -> chi cham vao Tk qua after() (thread-safe).
        self.after(0, self._after_stopped)

    def _after_stopped(self):
        self.lbl_run_status.config(text="Dang dung.")
        self._refresh_controls()
        if self._closing:
            self.destroy()

    def _refresh_controls(self):
        running = self.controller.is_running()
        self.btn_start_browser.config(state="disabled" if running else "normal")
        self.btn_start_serve.config(state="disabled" if running else "normal")
        self.btn_stop.config(state="normal" if running else "disabled")
        for b in (
            self.btn_browser_normal, self.btn_browser_incognito,
            self.btn_cust_shell, self.btn_cust_claude, self.btn_cust_codex, self.btn_cust_check,
        ):
            b.config(state="normal" if running else "disabled")
        if running:
            self.lbl_run_status.config(text="Dang chay (%s)." % self.controller.mode)

    # -- Trinh duyet song song --------------------------------------------------

    def _open_browser(self, incognito):
        """Mo 1 tien trinh browser.py doc lap, khong gan voi vong dieu khien proxy
        cua GUI (dong tab nay KHONG lam dung proxy) -> chay song song thoai mai voi
        CUST Shell/Claude/Codex. Dung port SOCKS5 + loai trinh duyet dang cau hinh.
        browser.py chi in vai dong log roi cho dong cua so Chrome/Edge (khong can
        ban phim) -> nhung duoc thanh 1 tab trong GUI thay vi bat 1 console rieng."""
        py = _venv_python()
        btype = self.cfg["browser"]["type"]
        socks_url = "socks5://%s:%d" % (self.cfg["proxy"]["listen_host"], self.cfg["proxy"]["listen_port"])
        args = [py, os.path.join(BASE_DIR, "browser.py"), "--browser", btype, "--proxy", socks_url]
        if incognito:
            args.append("--incognito")
        else:
            # Profile co dinh (khong phai temp) -> giu lai session dang nhap giua
            # cac lan mo/dong trinh duyet thuong o mang CUS.
            profile_dir = os.path.join(BASE_DIR, ".cus-profiles", btype)
            os.makedirs(profile_dir, exist_ok=True)
            args += ["--profile-dir", profile_dir]
        title = "%s%s" % (btype, " (an danh)" if incognito else "")
        try:
            proc = subprocess.Popen(
                args, cwd=BASE_DIR, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Loi", "Khong mo duoc trinh duyet: %r" % exc)
            return
        self._add_proc_tab(title, proc)

    def _add_proc_tab(self, title, proc):
        frame = ttk.Frame(self.proc_notebook)
        text = scrolledtext.ScrolledText(frame, height=8, font=("Consolas", 9), state="disabled")
        text.pack(fill="both", expand=True, side="top")
        ttk.Button(frame, text="Dong tab", command=lambda: self._close_proc_tab(frame, proc)).pack(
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
        self._proc_queue.put((frame, "[gui] tien trinh da ket thuc (rc=%s)\n" % proc.returncode))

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
            self._append_log("[gui] da mo cua so moi: cust.py %s\n" % app)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Loi", "Khong mo duoc '%s': %r" % (app, exc))

    def _check_egress(self):
        self._append_log("[gui] dang kiem tra egress qua proxy CUS...\n")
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
        except Exception as exc:  # noqa: BLE001
            self._log_queue.put("[gui] loi kiem tra egress: %r\n" % exc)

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
        if "error" in info:
            return
        self.lbl_lan.config(text="LAN IP: %s" % (info["lan_ip"] or "?"))
        self.lbl_wifi_ip.config(text="Wi-Fi IP: %s" % (info["wifi_ip"] or "?"))
        cur_ssid = info["wifi_ssid"] or "(chua noi)"
        expect_ssid = self.cfg["wifi"]["ssid"]
        ok_ssid = bool(info["wifi_ssid"]) and info["wifi_ssid"] == expect_ssid
        self.lbl_ssid.config(text="Wi-Fi SSID: %s" % cur_ssid, foreground=("#0a7d00" if ok_ssid else "#b35c00"))
        self.lbl_admin.config(
            text="Quyen Admin: %s" % ("Co" if info["is_admin"] else "Khong"),
            foreground=("#0a7d00" if info["is_admin"] else "#b35c00"),
        )
        self.lbl_socks.config(
            text="SOCKS5 (%d): %s" % (self.cfg["proxy"]["listen_port"], "dang chay" if info["socks_open"] else "dang dung"),
            foreground=("#0a7d00" if info["socks_open"] else "#666666"),
        )
        self.lbl_http.config(
            text="HTTP proxy (%d): %s" % (self.cfg["proxy"]["http_port"], "dang chay" if info["http_open"] else "dang dung"),
            foreground=("#0a7d00" if info["http_open"] else "#666666"),
        )
        if self.cfg["routing"]["prefer_lan_default"] and not info["is_admin"]:
            self.lbl_warn.config(
                text="CANH BAO: 'Uu tien LAN mac dinh' dang bat nhung cua so nay KHONG co quyen Admin -> "
                     "routing se KHONG doi, cac app khac co the di nham Wi-Fi CUS."
            )
        else:
            self.lbl_warn.config(text="")

    # -- Close ---------------------------------------------------------------

    def _on_close(self):
        if self.controller.is_running():
            if not messagebox.askyesno("Thoat", "Proxy dang chay. Dung va don dep truoc khi thoat?"):
                return
            self._closing = True
            self.lbl_run_status.config(text="Dang dung va don dep...")
            self.controller.stop()
            self._wait_close(0)
        else:
            self.status_poller.stop()
            self.destroy()

    def _wait_close(self, waited_ms):
        if not self.controller.is_running() or waited_ms > 10000:
            self.status_poller.stop()
            self.destroy()
            return
        self.after(200, lambda: self._wait_close(waited_ms + 200))


def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
