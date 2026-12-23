"""guiapp/app.py - the main NetworkCoordinator Tkinter window.

Wraps core.coordinator (SOCKS5 + HTTP proxies) and core.cust (tools launched
through the HTTP proxy). Dark theme built on ttk "clam" (stdlib only), with the
Windows dark title bar. Layout, top to bottom:
  - Status banner: dot + one-line headline ("safe to launch tools via CUS?"),
    tinted by state (emerald ready, amber partial/checking, rose stopped/error),
    and an ADMIN pill (plus "Relaunch as Admin" when not elevated).
  - Two cards: Corporate LAN (LAN IP, default route) and CUS tunnel (SSID,
    Wi-Fi IP, SOCKS5/HTTP status pills). Then the egress row.
  - Proxies row: "Start serve mode" (primary), Stop, "Start with browser"
    (secondary; its browser window is tied to the proxies' lifetime), Settings.
  - "Launch via CUS" dock: Browser / Incognito (each an independent
    `python -m core.browser` process), CUST shell, Claude, Codex,
    Zed, VS Code.
  - Collapsible Settings: a few config.yaml fields.
  - Tabbed terminal: the Log (prefixes, addresses and errors colored), plus one
    tab per browser opened from the GUI.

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
import math
import os
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import font as tkfont
from tkinter import messagebox, ttk

from core import coordinator, cust, netdetect

from .config_editor import save_quick_config
from .controller import BASE_DIR, CONFIG_PATH, ProxyController, SimpleCli, StatusPoller, _TeeWriter, _venv_python

# Slate Dark palette (see DESIGN.md). Every color the UI uses is a role here.
# Text roles are >= 4.5:1 on bg/surface (control borders >= 3:1); ok/warn/err
# are dots and borders, the *_text variants are the readable versions.
# tint = banner background opacity.
P = dict(
    tint=0.14,
    bg="#0F172A", surface="#1E293B", border="#334155", border_ctl="#64748B", field="#0B1220",
    text="#F8FAFC", muted="#94A3B8", dim="#64748B",
    ok="#10B981", warn="#F59E0B", err="#F43F5E",
    ok_text="#10B981", warn_text="#F59E0B", err_text="#FB7185",
    accent="#F8FAFC", accent_fg="#0F172A", accent_hover="#E2E8F0", accent_pressed="#CBD5E1",
    chip="#1E293B", chip_hover="#334155", chip_pressed="#475569",
    term_bg="#090D16", term_fg="#E2E8F0", term_sep="#334155", term_addr="#FFFFFF",
    term_warn="#F59E0B", term_err="#FB7185", term_thumb="#334155", term_sel="#334155",
    prefix=dict(gui="#22D3EE", coord="#60A5FA", cust="#A78BFA", proxy="#34D399", other="#94A3B8"),
)
PILL_TINT = 0.12  # pill background = state color at 12%; stronger tints drop pill text below 4.5:1

# Log prefix -> color group in P["prefix"]; unknown prefixes use "other".
PREFIX_GROUP = {
    "gui": "gui", "coord": "coord", "cust": "cust", "proxy": "proxy", "httpproxy": "proxy",
    "browser": "other", "netdetect": "other",
}
_RE_PREFIX = re.compile(r"^\[(\w+)\]")
_RE_ADDR = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d{2,5})?\b|(?<=:)\d{2,5}\b")
_RE_ERR = re.compile(r"\b(ERROR|FAILED|Traceback|Exception|Error|failed)\b")
_RE_WARN = re.compile(r"\b(WARNING|WARN|warning|timed out)\b")
_RE_SEP = re.compile(r"^\s*([-=_*#~])\1{3,}\s*$")


def _mix(color, base, t):
    """Blend `color` over `base` at opacity t (0..1); used for state tints."""
    a = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(base[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(x * t + y * (1 - t)) for x, y in zip(a, b))


def _dark_titlebar(win):
    """Ask DWM for a dark window frame (Windows 10 1809+). Silently no-op elsewhere."""
    try:
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        on = ctypes.c_int(1)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE; 19 on builds before 20H1
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(on), ctypes.sizeof(on)) == 0:
                break
    except Exception:  # noqa: BLE001
        pass


# -- Launcher icons ------------------------------------------------------------
# Each icon is geometry on an 18x18 grid: a test(x, y) -> bool for "inside the
# ink". _icon() supersamples it 4x4 per pixel for anti-aliased edges. Strokes
# use distance-to-segment, so line ends and joins come out round.

ICON_SIZE = 18


def _seg_dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def _edge_dist(px, py, pts):
    return min(_seg_dist(px, py, *pts[i], *pts[(i + 1) % len(pts)]) for i in range(len(pts)))


def _inside(px, py, pts):
    """Even-odd point-in-polygon test."""
    hit = False
    for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
        if (ay > py) != (by > py) and px < ax + (py - ay) * (bx - ax) / (by - ay):
            hit = not hit
    return hit


def _ngon(n, r, start_deg, cx=9.0, cy=9.0, inner=None):
    """Regular polygon, or a star when `inner` (inner radius) is given."""
    step = 360.0 / n / (2 if inner else 1)
    pts = []
    for i in range(n * (2 if inner else 1)):
        rad = inner if inner and i % 2 else r
        a = math.radians(start_deg + i * step)
        pts.append((cx + rad * math.cos(a), cy + rad * math.sin(a)))
    return pts


_SHIELD = [(9, 1.6), (15.4, 3.9), (15, 9.8), (9, 16.4), (3, 9.8), (2.6, 3.9)]
_HEX = _ngon(6, 8.1, -90)
_BOLT = [(10.4, 3.9), (5.9, 10), (8.7, 10), (7.6, 14.1), (12.1, 8), (9.3, 8)]
_STAR = _ngon(8, 8.4, -90, inner=3.1)


def _globe(x, y):
    d = math.hypot(x - 9, y - 9)
    if abs(d - 7.5) <= 0.9:  # outline
        return True
    if d > 7.5:
        return False
    e = math.hypot((x - 9) / 3.4, (y - 9) / 7.5)  # meridian ellipse
    return abs(e - 1) * 3.4 <= 0.85 or abs(y - 9) <= 0.85 or abs(x - 9) <= 0.8


def _shield(x, y):
    # Outline plus a filled left half: a "masked" shield for private browsing.
    return _edge_dist(x, y, _SHIELD) <= 0.9 or (x <= 9 and _inside(x, y, _SHIELD))


def _prompt(x, y):
    chevron = min(_seg_dist(x, y, 3.2, 4.4, 8.4, 9), _seg_dist(x, y, 8.4, 9, 3.2, 13.6))
    return chevron <= 1.2 or _seg_dist(x, y, 10.2, 13.6, 15.2, 13.6) <= 1.2


def _sparkle(x, y):
    return _inside(x, y, _STAR)


def _hex_bolt(x, y):
    return _edge_dist(x, y, _HEX) <= 0.85 or _inside(x, y, _BOLT)


def _zed(x, y):
    return min(_seg_dist(x, y, 3.5, 4, 14.5, 4), _seg_dist(x, y, 14.5, 4, 3.5, 14),
               _seg_dist(x, y, 3.5, 14, 14.5, 14)) <= 1.1


def _vscode(x, y):
    # Ribbon: a solid right spine and a "<" folded into it.
    return 12.4 <= x <= 15.6 and 2 <= y <= 16 or min(
        _seg_dist(x, y, 12.6, 3.2, 2.8, 11.6), _seg_dist(x, y, 12.6, 14.8, 2.8, 6.4)) <= 1.1


ICON_SHAPES = {"browser": _globe, "incognito": _shield, "shell": _prompt, "claude": _sparkle, "codex": _hex_bolt,
               "zed": _zed, "vscode": _vscode}


def _icon(master, shape, fg, bg, ss=4):
    """Rasterize `shape` as an 18x18 PhotoImage: ink in `fg`, edges blended
    toward `bg` (the chip color), empty pixels fully transparent."""
    img = tk.PhotoImage(master=master, width=ICON_SIZE, height=ICON_SIZE)
    clear, rows = [], []
    for y in range(ICON_SIZE):
        row = []
        for x in range(ICON_SIZE):
            cov = sum(shape(x + (i + 0.5) / ss, y + (j + 0.5) / ss) for i in range(ss) for j in range(ss)) / ss ** 2
            row.append(_mix(fg, bg, cov))
            if cov == 0:
                clear.append((x, y))
        rows.append("{" + " ".join(row) + "}")
    img.put(" ".join(rows))
    for x, y in clear:
        img.transparency_set(x, y, True)
    return img


def _reason(exc):
    """Readable error reason (not a repr): 'File not found' instead of FileNotFoundError(2, ...)."""
    return getattr(exc, "strerror", None) or str(exc) or type(exc).__name__


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("NetworkCoordinator")
        self.geometry("840x680")
        self.minsize(820, 620)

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
        self._roles = {}  # widget -> {option: palette role}, see _paint

        self._build_ui()
        _dark_titlebar(self)
        self._load_config_into_fields()

        self.status_poller = StatusPoller(lambda: self.cfg, self._status_queue)
        self.status_poller.start()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(150, self._poll_queues)
        self._refresh_controls()

    # -- UI construction ---------------------------------------------------

    def _init_fonts(self):
        fams = set(tkfont.families(self))
        self.mono = next((f for f in ("Cascadia Mono", "Consolas") if f in fams), "Courier New")
        ui = "Segoe UI"
        self.f_ui = (ui, 9)
        self.f_ui_bold = (ui, 9, "bold")
        self.f_head = (ui, 12, "bold")
        self.f_title = (ui, 10, "bold")
        self.f_mono = (self.mono, 10)
        self.f_mono_small = (self.mono, 9)

    def _setup_style(self):
        """ttk 'clam' themed from the palette P. clam is the only stock theme that
        honours background/border colors on Windows; lightcolor/darkcolor equal
        the background so its bevels disappear and controls read flat."""
        self.configure(bg=P["bg"])
        s = ttk.Style(self)
        s.theme_use("clam")
        s.configure(
            ".", background=P["bg"], foreground=P["text"], bordercolor=P["border"],
            lightcolor=P["bg"], darkcolor=P["bg"], troughcolor=P["bg"], focuscolor=P["dim"],
            selectbackground=P["border"], selectforeground=P["text"], fieldbackground=P["field"],
            insertcolor=P["text"], font=self.f_ui,
        )
        s.configure("TFrame", background=P["bg"])
        s.configure("TLabel", background=P["bg"], foreground=P["text"])
        s.configure("Muted.TLabel", background=P["bg"], foreground=P["muted"])

        def button(name, bg, fg, border, hover, pressed, font=self.f_ui, padding=(12, 6), disabled_bg=None):
            s.configure(name, background=bg, foreground=fg, bordercolor=border, lightcolor=bg, darkcolor=bg,
                        padding=padding, font=font, relief="flat", focusthickness=1)
            flat = [("disabled", disabled_bg or P["surface"]), ("pressed", pressed), ("active", hover)]
            s.map(name, background=flat, lightcolor=flat, darkcolor=flat,
                  foreground=[("disabled", P["dim"])],
                  bordercolor=[("disabled", P["border"]), ("focus", P["border_ctl"])])

        button("TButton", P["chip"], P["text"], P["border_ctl"], P["chip_hover"], P["chip_pressed"])  # secondary
        # The disabled Primary keeps its own fill so "can't start now" is obvious.
        button("Primary.TButton", P["accent"], P["accent_fg"], P["accent"], P["accent_hover"], P["accent_pressed"],
               font=self.f_ui_bold, padding=(16, 7), disabled_bg=P["border"])
        button("Danger.TButton", P["surface"], P["err_text"], _mix(P["err"], P["surface"], 0.55),
               _mix(P["err"], P["surface"], 0.16), _mix(P["err"], P["surface"], 0.28),
               font=self.f_ui_bold, padding=(14, 7))
        button("Launcher.TButton", P["chip"], P["text"], P["border"], P["chip_hover"], P["chip_pressed"],
               padding=(10, 6))
        # space = gap between the 18px icon and the label; width=0 sizes each button to its
        # content (the theme default min width does not fit five launchers at 680px).
        s.configure("Launcher.TButton", space=7, width=0)

        s.configure("TEntry", fieldbackground=P["field"], foreground=P["text"], bordercolor=P["border_ctl"],
                    lightcolor=P["field"], darkcolor=P["field"], padding=4)
        s.map("TEntry", bordercolor=[("focus", P["text"])], lightcolor=[("focus", P["field"])])
        s.configure("TCombobox", fieldbackground=P["field"], background=P["chip"], foreground=P["text"],
                    arrowcolor=P["muted"], bordercolor=P["border_ctl"], lightcolor=P["field"],
                    darkcolor=P["field"], padding=3)
        s.map("TCombobox", fieldbackground=[("readonly", P["field"])], selectbackground=[("readonly", P["field"])],
              selectforeground=[("readonly", P["text"])], background=[("active", P["chip_hover"])],
              bordercolor=[("focus", P["text"])])
        self.option_add("*TCombobox*Listbox.background", P["surface"])
        self.option_add("*TCombobox*Listbox.foreground", P["text"])
        self.option_add("*TCombobox*Listbox.selectBackground", P["border"])
        self.option_add("*TCombobox*Listbox.selectForeground", P["text"])
        s.configure("TCheckbutton", background=P["bg"], foreground=P["text"], indicatorbackground=P["field"],
                    indicatorforeground=P["text"], upperbordercolor=P["border_ctl"], lowerbordercolor=P["border_ctl"])
        s.map("TCheckbutton", background=[("active", P["bg"])], indicatorbackground=[("selected", P["ok"])],
              indicatorforeground=[("selected", P["surface"])])
        s.configure("TLabelframe", background=P["bg"], bordercolor=P["border"], lightcolor=P["bg"], darkcolor=P["bg"])
        s.configure("TLabelframe.Label", background=P["bg"], foreground=P["muted"], font=self.f_ui_bold)

        s.configure("TNotebook", background=P["bg"], bordercolor=P["border"], lightcolor=P["bg"],
                    darkcolor=P["bg"], tabmargins=(0, 0, 0, 0))
        s.configure("TNotebook.Tab", background=P["chip"], foreground=P["muted"], bordercolor=P["border"],
                    lightcolor=P["chip"], darkcolor=P["chip"], padding=(12, 4), font=self.f_ui)
        s.map("TNotebook.Tab", background=[("selected", P["term_bg"])], foreground=[("selected", P["term_fg"])],
              lightcolor=[("selected", P["term_bg"])], darkcolor=[("selected", P["term_bg"])])

        s.configure("Term.Vertical.TScrollbar", troughcolor=P["term_bg"], background=P["term_thumb"],
                    bordercolor=P["term_bg"], lightcolor=P["term_thumb"], darkcolor=P["term_thumb"],
                    arrowcolor=P["muted"], arrowsize=11, gripcount=0)
        hover = _mix(P["term_fg"], P["term_thumb"], 0.2)
        s.map("Term.Vertical.TScrollbar", background=[("active", hover)],
              lightcolor=[("active", hover)], darkcolor=[("active", hover)])

    def _paint(self, widget, **roles):
        """Set tk color options from palette roles (e.g. fg="muted"). The roles are
        remembered so child labels can inherit their parent's background role."""
        self._roles.setdefault(widget, {}).update(roles)
        widget.config(**{opt: P[role] for opt, role in roles.items()})
        return widget

    def _frame(self, parent, bg="bg", border=None, **kw):
        f = tk.Frame(parent, highlightthickness=1 if border else 0, **kw)
        return self._paint(f, bg=bg, **({"highlightbackground": border} if border else {}))

    def _label(self, parent, text="", fg="text", font=None, bg=None, **kw):
        bg = bg or self._roles.get(parent, {}).get("bg", "bg")
        return self._paint(tk.Label(parent, text=text, font=font or self.f_ui, **kw), fg=fg, bg=bg)

    def _card(self, parent, title, subtitle):
        card = self._frame(parent, bg="surface", border="border", padx=14, pady=12)
        card.title = self._label(card, title, font=self.f_title)
        card.title.grid(row=0, column=0, columnspan=2, sticky="w")
        card.subtitle = self._label(card, subtitle, fg="muted", justify="left", wraplength=280)
        card.subtitle.grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 8))
        card.columnconfigure(1, weight=1)
        return card

    def _fact(self, card, row, key):
        """Key/value row; the key label is kept on `val.key` for rows whose
        meaning changes (e.g. "Wi-Fi SSID" vs "Adapter")."""
        key_lbl = self._label(card, key, fg="muted")
        key_lbl.grid(row=row, column=0, sticky="nw", padx=(0, 12), pady=2)
        val = self._label(card, "...", font=self.f_mono, justify="left", wraplength=190)
        val.grid(row=row, column=1, sticky="w", pady=2)
        val.key = key_lbl
        return val

    def _pill(self, parent, text):
        return tk.Label(parent, text=text, font=self.f_mono_small, padx=8, pady=2)

    def _terminal(self, parent):
        """Log pane: tk.Text + a themed ttk scrollbar (ScrolledText's tk
        scrollbar ignores colors on Windows)."""
        frame = self._frame(parent, bg="term_bg")
        text = tk.Text(
            frame, font=self.f_mono_small, relief="flat", borderwidth=0, highlightthickness=0,
            padx=10, pady=8, wrap="word", height=8, state="disabled", spacing1=1,
        )
        bar = ttk.Scrollbar(frame, orient="vertical", style="Term.Vertical.TScrollbar", command=text.yview)
        text.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        # Order matters: later tags win, so addresses stay bright on error lines.
        for tag in ("sep", "warn", "err", "p_gui", "p_coord", "p_cust", "p_proxy", "p_other", "addr"):
            text.tag_configure(tag)
        self._style_term(text)
        return frame, text

    def _style_term(self, text):
        text.configure(bg=P["term_bg"], fg=P["term_fg"], insertbackground=P["term_fg"],
                       selectbackground=P["term_sel"], selectforeground=P["term_fg"])
        text.tag_configure("sep", foreground=P["term_sep"])
        text.tag_configure("warn", foreground=P["term_warn"])
        text.tag_configure("err", foreground=P["term_err"])
        for group, color in P["prefix"].items():
            text.tag_configure("p_" + group, foreground=color)
        text.tag_configure("addr", foreground=P["term_addr"])

    def _write_term(self, text, chunk):
        """Append `chunk` and (re)color every line it touched. Chunks can arrive
        mid-line (stdout tee), so tagging runs on whole lines after the insert."""
        first = int(text.index("end-1c").split(".")[0])
        text.config(state="normal")
        text.insert("end", chunk)
        last = int(text.index("end-1c").split(".")[0])
        for n in range(first, last + 1):
            start, end = "%d.0" % n, "%d.end" % n
            line = text.get(start, end)
            for tag in text.tag_names(start):
                text.tag_remove(tag, start, end)
            if _RE_SEP.match(line):
                text.tag_add("sep", start, end)
                continue
            if _RE_ERR.search(line):
                text.tag_add("err", start, end)
            elif _RE_WARN.search(line):
                text.tag_add("warn", start, end)
            m = _RE_PREFIX.match(line)
            if m:
                text.tag_add("p_" + PREFIX_GROUP.get(m.group(1), "other"), start, "%d.%d" % (n, m.end()))
            for m in _RE_ADDR.finditer(line):
                text.tag_add("addr", "%d.%d" % (n, m.start()), "%d.%d" % (n, m.end()))
        text.see("end")
        text.config(state="disabled")

    def _set_banner(self, text, state):
        color = P[state]
        tint = _mix(color, P["bg"], P["tint"])
        self.banner.config(bg=tint, highlightbackground=_mix(color, P["bg"], 0.6))
        self.lbl_dot.config(bg=tint, fg=color)
        self.lbl_headline.config(bg=tint, fg=P["text"], text=text)

    def _build_ui(self):
        # Reading order: banner (safe to launch tools yet?) -> network cards ->
        # start/stop proxies -> launch dock -> (Settings, hidden) -> terminal.
        self._init_fonts()
        self._setup_style()

        # -- Status banner ------------------------------------------------------
        self.banner = tk.Frame(self, highlightthickness=1, padx=14, pady=10)
        self.banner.pack(fill="x", padx=12, pady=(12, 0))
        self.lbl_dot = tk.Label(self.banner, text="●", font=(self.f_ui[0], 13))
        self.lbl_dot.grid(row=0, column=0, padx=(0, 10))
        self.lbl_headline = tk.Label(self.banner, font=self.f_head, anchor="w", justify="left", wraplength=420)
        self.lbl_headline.grid(row=0, column=1, sticky="w")
        self.btn_admin = ttk.Button(self.banner, text="Relaunch as Admin", command=self._relaunch_as_admin)
        self.btn_admin.grid(row=0, column=2, padx=(8, 8))
        self.btn_admin.grid_remove()  # shown only when the window is NOT Admin
        self.lbl_admin = tk.Label(self.banner, text="ADMIN", font=(self.mono, 8, "bold"), padx=8, pady=2)
        self._paint(self.lbl_admin, bg="border", fg="muted")
        self.lbl_admin.grid(row=0, column=3)
        self.banner.columnconfigure(1, weight=1)
        self._set_banner("Checking network...", "warn")

        # -- Topology cards -----------------------------------------------------
        cards = self._frame(self)
        cards.pack(fill="x", padx=12, pady=(10, 0))
        cards.columnconfigure(0, weight=1, uniform="card")
        cards.columnconfigure(1, weight=1, uniform="card")
        self.card_lan = lan = self._card(cards, "Corporate LAN", "Default route for other apps and databases")
        lan.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        self.lbl_lan = self._fact(lan, 2, "LAN IP")
        self.lbl_route = self._fact(lan, 3, "Default route")
        # Title and the first two rows follow the CUS transport (Wi-Fi or wired).
        self.card_cus = cus = self._card(cards, "CUS", "Proxied tools only, bound to the CUS IP")
        cus.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        self.lbl_ssid = self._fact(cus, 2, "Wi-Fi SSID")
        self.lbl_cus_ip = self._fact(cus, 3, "CUS IP")
        pills = self._frame(cus, bg="surface")
        pills.grid(row=4, column=0, columnspan=2, sticky="w", pady=(8, 0))
        self.lbl_socks = self._pill(pills, "SOCKS5 :%d" % self.cfg["proxy"]["listen_port"])
        self.lbl_socks.pack(side="left")
        self.lbl_http = self._pill(pills, "HTTP :%d" % self.cfg["proxy"]["http_port"])
        self.lbl_http.pack(side="left", padx=(6, 0))
        for pill in (self.lbl_socks, self.lbl_http):
            self._paint(pill, bg="border", fg="muted")

        # -- Egress row + warnings ----------------------------------------------
        egress = self._frame(self)
        egress.pack(fill="x", padx=12, pady=(10, 0))
        self._label(egress, "Egress", fg="muted").grid(row=0, column=0, sticky="w", padx=(2, 12))
        self.lbl_egress = self._label(egress, "not checked", fg="muted", font=self.f_mono, anchor="w", wraplength=420)
        self.lbl_egress.grid(row=0, column=1, sticky="w")
        self.btn_cust_check = ttk.Button(egress, text="Check egress", command=self._check_egress)
        self.btn_cust_check.grid(row=0, column=2, sticky="e")
        self.lbl_warn = self._label(egress, fg="warn_text", justify="left", wraplength=640)
        self.lbl_warn.grid(row=1, column=0, columnspan=3, sticky="w", padx=2, pady=(8, 0))
        self.lbl_warn.grid_remove()
        egress.columnconfigure(1, weight=1)

        # -- Proxies: serve is the primary action; browser mode is secondary ----
        ctrl = self._frame(self)
        ctrl.pack(fill="x", padx=12, pady=(14, 0))
        self.btn_start_serve = ttk.Button(ctrl, text="Start serve mode", style="Primary.TButton",
                                          command=lambda: self._start(mode="serve"))
        self.btn_start_serve.pack(side="left")
        self.btn_stop = ttk.Button(ctrl, text="Stop", style="Danger.TButton", command=self._stop)
        self.btn_stop.pack(side="left", padx=(8, 0))
        self.btn_settings = ttk.Button(ctrl, text="Settings", width=13, command=self._toggle_settings)
        self.btn_settings.pack(side="right")
        self.btn_start_browser = ttk.Button(ctrl, text="Start with browser", command=lambda: self._start(mode="browser"))
        self.btn_start_browser.pack(side="right", padx=(0, 8))
        # Packed last so the buttons keep their size; long states wrap instead.
        self.lbl_run_status = self._label(ctrl, "Stopped.", fg="muted", justify="left", wraplength=150)
        self.lbl_run_status.pack(side="left", padx=(12, 8))

        # -- Launch via CUS dock -------------------------------------------------
        dock = self._frame(self, bg="surface", border="border", padx=10, pady=8)
        dock.pack(fill="x", padx=12, pady=(10, 12))
        self._label(dock, "Launch via CUS", fg="muted").pack(side="left", padx=(2, 12))

        # PhotoImages must stay referenced or Tk drops them; kept on self.
        self.icons = {}

        def launcher(shape, name, command, gap=4):
            on = _icon(self, ICON_SHAPES[shape], P["text"], P["chip"])
            off = _icon(self, ICON_SHAPES[shape], P["dim"], P["chip"])
            self.icons[shape] = (on, off)
            b = ttk.Button(dock, text=name, image=(on, "disabled", off), compound="left",
                           style="Launcher.TButton", command=command)
            b.pack(side="left", padx=(gap, 0))
            return b

        self.btn_browser_normal = launcher("browser", "Browser", lambda: self._open_browser(incognito=False), gap=0)
        self.btn_browser_incognito = launcher("incognito", "Incognito", lambda: self._open_browser(incognito=True))
        self.btn_cust_shell = launcher("shell", "CUST shell", lambda: self._open_console("shell"), gap=12)
        self.btn_cust_claude = launcher("claude", "Claude", lambda: self._open_console("claude"))
        self.btn_cust_codex = launcher("codex", "Codex", lambda: self._open_console("codex"))
        self.btn_cust_zed = launcher("zed", "Zed", lambda: self._open_console("zed"))
        self.btn_cust_vscode = launcher("vscode", "VS Code", self._open_vscode)

        # -- Settings (hidden by default, rarely changed) -----------------------
        self.settings_frame = cfg_frame = ttk.LabelFrame(self, text="Settings", padding=(10, 6, 10, 10))
        cell = {"sticky": "w", "padx": 4, "pady": 4}

        ttk.Label(cfg_frame, text="SSID", style="Muted.TLabel").grid(row=0, column=0, **cell)
        self.var_ssid = tk.StringVar()
        ent_ssid = ttk.Entry(cfg_frame, textvariable=self.var_ssid, width=24)
        ent_ssid.grid(row=0, column=1, **cell)

        ttk.Label(cfg_frame, text="Wi-Fi password", style="Muted.TLabel").grid(row=0, column=2, **cell)
        self.var_password = tk.StringVar()
        ent_pw = ttk.Entry(cfg_frame, textvariable=self.var_password, width=20, show="*")
        ent_pw.grid(row=0, column=3, **cell)
        for ent in (ent_ssid, ent_pw):
            ent.bind("<Return>", lambda _e: self._save_config())

        ttk.Label(cfg_frame, text="Browser", style="Muted.TLabel").grid(row=1, column=0, **cell)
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
        self.lbl_saved = ttk.Label(cfg_frame, text="")
        self._paint(self.lbl_saved, foreground="muted")
        self.lbl_saved.grid(row=1, column=4, padx=(8, 0), sticky="e")
        cfg_frame.columnconfigure(4, weight=1)

        # -- Log + one tab per open browser, in a shared notebook ---------------
        self.proc_notebook = ttk.Notebook(self)
        self.proc_notebook.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        log_frame, self.log_text = self._terminal(self.proc_notebook)
        self.proc_notebook.add(log_frame, text="Log")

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
            self._paint(self.lbl_saved, foreground="warn_text").config(text="SSID is empty")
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
            self._paint(self.lbl_saved, foreground="muted").config(text="Saved %s" % time.strftime("%H:%M"))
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
            self.btn_cust_shell, self.btn_cust_claude, self.btn_cust_codex, self.btn_cust_zed,
            self.btn_cust_vscode,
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
        frame = self._frame(self.proc_notebook, bg="term_bg")
        ttk.Button(frame, text="Close tab (browser window stays open)", command=lambda: self._close_proc_tab(frame, proc)).pack(
            side="bottom", anchor="e", padx=8, pady=6
        )
        term, text = self._terminal(frame)
        term.pack(fill="both", expand=True, side="top")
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

    def _open_vscode(self):
        # Checked here too: the console closes before its error can be read.
        if cust.vscode_conflict(cust.app_argv(self.cfg, "vscode")):
            messagebox.showwarning("VS Code is already open",
                                   "An open VS Code keeps its current network.\n\n"
                                   "Close all VS Code windows, then try again.")
            return
        self._open_console("vscode")

    def _check_egress(self):
        if self._egress_busy:
            return
        self._egress_busy = True
        self.btn_cust_check.config(state="disabled")
        self._paint(self.lbl_egress, fg="muted").config(text="checking...")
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
                egress = ("OK, public IP %s at %s" % (ip.group(1) if ip else "?", time.strftime("%H:%M")), "ok_text")
            else:
                egress = ("failed at %s, see Log" % time.strftime("%H:%M"), "warn_text")
        except subprocess.TimeoutExpired:
            self._log_queue.put("[gui] egress check timed out after 25 s.\n")
            egress = ("timed out at %s (no answer in 25 s)" % time.strftime("%H:%M"), "warn_text")
        except Exception as exc:  # noqa: BLE001
            self._log_queue.put("[gui] egress check failed: %s\n" % _reason(exc))
            egress = ("failed at %s, see Log" % time.strftime("%H:%M"), "warn_text")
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
                self._write_term(text, line)
        self.after(150, self._poll_queues)

    def _append_log(self, text):
        self._write_term(self.log_text, text)

    def _apply_status(self, info):
        """Status samples from the poller: update app state, then draw."""
        if "egress" in info:
            text, role = info["egress"]
            self._paint(self.lbl_egress, fg=role).config(text=text)
            self._egress_busy = False
            self._refresh_controls()
            return
        if info.get("ts", 0) < self._stopped_at:
            return  # sampled before the proxies stopped -> "open" ports are stale
        if "error" in info:
            # Keep the old values but say clearly they are no longer updating.
            self._set_banner("Status unavailable, retrying", "err")
            self.lbl_warn.config(text="Status check failed: %s" % info["error"])
            self.lbl_warn.grid()
            return
        ports_open = info["socks_open"] or info["http_open"]
        if ports_open != self._ports_open:
            self._ports_open = ports_open
            self._refresh_controls()
        cus = info["cus"]
        single = info["lan_ip"] is None  # no corporate LAN -> CUS is the only network
        expect_ssid = self.cfg["wifi"]["ssid"]

        # Corporate LAN card
        if single:
            self.card_lan.subtitle.config(text="Not detected: single-NIC mode, CUS is the only network")
            self._paint(self.lbl_lan, fg="muted").config(text="none")
        else:
            self.card_lan.subtitle.config(text="Default route for other apps and databases")
            self._paint(self.lbl_lan, fg="text").config(text="%s (%s)" % (info["lan_ip"], info["lan_iface"]))
        route = info.get("route")
        route_on_cus = bool(route) and route == cus["iface"]
        self._paint(self.lbl_route, fg="warn_text" if route_on_cus and not single else "text").config(
            text=("%s (CUS adapter)" % route) if route_on_cus else (route or "?"))

        # CUS card: title and first row follow the transport.
        if cus["kind"] == "wifi":
            self.card_cus.title.config(text="CUS (Wi-Fi: %s)" % expect_ssid)
            self.lbl_ssid.key.config(text="Wi-Fi SSID")
            cur_ssid = cus["ssid"]
            if not cur_ssid:
                self._paint(self.lbl_ssid, fg="warn_text").config(text="not connected")
            elif cur_ssid == expect_ssid:
                self._paint(self.lbl_ssid, fg="ok_text").config(text=cur_ssid)
            else:
                self._paint(self.lbl_ssid, fg="warn_text").config(text="%s (expected %s)" % (cur_ssid, expect_ssid))
        else:
            self.card_cus.title.config(text="CUS (LAN: %s)" % cus["iface"])
            self.lbl_ssid.key.config(text="Adapter")
            self._paint(self.lbl_ssid, fg="ok_text" if cus["ip"] else "warn_text").config(text="%s (wired)" % cus["iface"])
        self._paint(self.lbl_cus_ip, fg="text" if cus["ip"] else "warn_text").config(
            text=cus["ip"] or ("no IP (cable unplugged?)" if cus["kind"] == "lan" else "no IP"))
        admin = info["is_admin"]
        self.lbl_admin.config(
            text="ADMIN" if admin else "NO ADMIN",
            fg=P["ok_text"] if admin else P["warn_text"],
            bg=_mix(P["ok"] if admin else P["warn"], P["bg"], PILL_TINT),
        )
        if admin:
            self.btn_admin.grid_remove()
        else:
            self.btn_admin.grid()
        # Pills say "on"/"off" in words too, so state never rests on color alone.
        for pill, name, port, up in (
            (self.lbl_socks, "SOCKS5", self.cfg["proxy"]["listen_port"], info["socks_open"]),
            (self.lbl_http, "HTTP", self.cfg["proxy"]["http_port"], info["http_open"]),
        ):
            pill.config(
                text="%s :%d  %s" % (name, port, "on" if up else "off"),
                fg=P["ok_text"] if up else P["muted"],
                bg=_mix(P["ok"] if up else P["muted"], P["surface"], PILL_TINT),
            )
        headline, state = self._headline(info, single, route_on_cus)
        self._set_banner(headline, state)
        # The metric only matters with two networks; single-NIC mode never changes it.
        if self.cfg["routing"]["prefer_lan_default"] and not info["is_admin"] and not single:
            self.lbl_warn.config(
                text="'Keep LAN default' is on, but this window is not Admin. "
                     "The metric will not change, so other apps may leave via CUS. Relaunch as Admin to fix."
            )
            self.lbl_warn.grid()
        else:
            self.lbl_warn.grid_remove()

    def _headline(self, info, single, route_on_cus):
        """One-line answer to 'is it safe to launch tools via CUS right now?',
        plus its banner state: "ok" (ready), "warn" (partial), "err" (stopped)."""
        socks, http = info["socks_open"], info["http_open"]
        cus = info["cus"]
        if not (socks or http):
            return "Proxies stopped", "err"
        if not (socks and http):
            return "Only one proxy is listening", "warn"
        if not cus["ip"]:
            if cus["kind"] == "lan":
                return "Proxies up, but CUS LAN '%s' has no IP" % cus["iface"], "warn"
            return "Proxies up, but Wi-Fi is not on %s" % self.cfg["wifi"]["ssid"], "warn"
        if single:
            return "Ready: CUS is the only network (single-NIC)", "ok"
        if route_on_cus:
            return "Ready, but other apps also default to CUS", "warn"
        return "Ready: launched tools leave via CUS", "ok"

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
