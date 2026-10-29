# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Per-application network routing on Windows when the machine is connected to LAN and Wi-Fi at the
same time. A local proxy binds its **outbound socket to the Wi-Fi adapter's source IP**, so only
clients pointed at that proxy leave via Wi-Fi (the "CUS" network); everything else — other apps,
databases, internal web/API — keeps using the corporate LAN.

The routing table and default gateway are **never modified**. The only system-level change is a
temporary Wi-Fi interface *metric* bump, which is restored on exit.

## Commands

```bash
# Install (uv preferred; add --native-tls when the network does SSL inspection)
uv sync

# GUI — the usual entry point
.venv\Scripts\pythonw.exe gui.py

# Browser mode: connect Wi-Fi, raise metric, start both proxies, open a browser (needs Admin)
.venv\Scripts\python.exe coordinator.py --config config.yaml

# Serve mode: both proxies + Wi-Fi monitor, no browser. Required before cust.py (needs Admin)
.venv\Scripts\python.exe coordinator.py --serve

# CUST shell — per-process HTTP_PROXY env for CLI tools (no Admin needed)
.venv\Scripts\python.exe cust.py check          # verify egress leaves via CUS
.venv\Scripts\python.exe cust.py shell
.venv\Scripts\python.exe cust.py claude         # any key under launcher.apps
.venv\Scripts\python.exe cust.py run -- curl https://api.ipify.org

# Run one module standalone for debugging
.venv\Scripts\python.exe -m core.netdetect                          # print Wi-Fi/LAN IP, SSID
.venv\Scripts\python.exe -m core.proxy --bind-ip 172.16.20.50       # SOCKS5 only
.venv\Scripts\python.exe -m core.httpproxy --bind-ip 172.16.20.50   # HTTP proxy only
.venv\Scripts\python.exe -m core.browser --browser chrome           # browser only (proxy must be up)

# Unit tests (stdlib unittest; OS calls are faked) and a syntax check. No linter is configured.
.venv\Scripts\python.exe -m unittest discover -s tests
.venv\Scripts\python.exe -m py_compile core/*.py guiapp/*.py
```

## Architecture

### The one idea everything rests on

`core/proxy.py:open_upstream(host, port, bind_ip)` passes `local_addr=(bind_ip, 0)` to
`asyncio.open_connection`. The OS then picks the route by source IP, so the connection leaves via
Wi-Fi even though the default gateway is LAN. **Both** listeners share this single function — the
HTTP proxy imports it from `core/proxy.py` rather than re-implementing the bind.

`bind_ip` may be a **callable**, not just a string. The coordinator passes a closure reading a
mutable `state` dict, which is how a DHCP lease change or a Wi-Fi reconnect updates both proxies
without restarting them. When it returns empty (Wi-Fi is down) `open_upstream` raises
`RuntimeError`, and each protocol translates that into its own error shape — SOCKS5 replies
`HOST_UNREACHABLE`, HTTP replies `502`.

### Two listeners, deliberately

| Listener | Port | Clients | Why both are needed |
|---|---|---|---|
| SOCKS5 (`core/proxy.py`) | 1080 | Chrome / Edge | Chromium does remote DNS over SOCKS |
| HTTP CONNECT (`core/httpproxy.py`) | 1081 | Claude Code, Codex, git, curl | These read only `HTTP_PROXY`/`HTTPS_PROXY`; Claude Code has no SOCKS support, and SOCKS5 is unreliable for Codex on Windows |

Sending a CLI tool to 1080 is the most common configuration mistake — it will simply fail.

### Module layout

Real logic lives in two packages. Three files at the repo root are **thin entry points** that
re-export and call `main()`; each has a caller that depends on its exact path:

- `cust.py` — shortcuts outside the repo (a `.cmd` on PATH, a `$PROFILE` function) run
  `D:\NetworkCoordinator\cust.py claude`. Never rename or move it.
- `gui.py` — launched by `gui.vbs` and by the GUI's "Relaunch as Admin".
- `coordinator.py` — the main CLI, referenced in docs and in hints that `cust.py` prints.

Every other module runs as `python -m core.<name>` (the GUI starts browsers with
`-m core.browser`). **Edit `core/` and `guiapp/`, never the root entry points.**

```
core/coordinator.py   orchestration: detect -> metric -> proxies -> browser/serve -> cleanup
core/proxy.py         SOCKS5 + open_upstream (the source-IP bind)
core/httpproxy.py     HTTP CONNECT + absolute-form, reuses open_upstream
core/netdetect.py     adapter/IP discovery, Wi-Fi connect, radio enable, metric set/restore
core/browser.py       launch Chrome/Edge with a throwaway profile
core/cust.py          per-process env launcher for CLI tools
guiapp/app.py         Tkinter window
guiapp/controller.py  runs coordinator.run() on a background thread + status polling
```

### Coordinator lifecycle

`core/coordinator.py` runs one asyncio loop that: resolves the CUS interface and IP (Wi-Fi or
wired), raises that interface's metric when a separate corporate LAN exists (dual-NIC) so the LAN
stays the default route, starts both listeners, launches the browser (or waits, in `--serve`), and
runs `_monitor_cus` every ~5 s.

Two details that are easy to break:

- **Blocking calls go through an executor.** `netsh`, PowerShell and `psutil` calls in the monitor
  are synchronous; `_check_and_recover_cus` is invoked via `loop.run_in_executor` so the proxies
  keep serving during a reconnect.
- **Reconnecting resets the metric.** `_check_and_recover_cus` re-asserts it after every
  successful reconnect, otherwise Windows silently makes Wi-Fi the default route again.

`_cleanup` must restore the interface metric to `automatic` and remove any temporary browser
profile. Every exit path — Ctrl+C, browser window closed, fatal error — has to reach it.

### CUS transport

CUS may be Wi-Fi or a wired adapter. `netdetect.detect_cus()` decides which (without
connecting anything) and both the coordinator (`resolve_cus`) and the GUI poller use it;
`netdetect.find_corp_lan()` finds the corporate LAN, and `None` means single-NIC mode, where
the metric is never touched. Interface names are matched **exactly** (`ip_of`) because
"Ethernet" is a substring of "Ethernet 2". `routing.cus_subnet` (default `172.16.0.0/12`)
both spots a wired CUS and keeps the corporate-LAN guess away from it.

### Admin boundary

Only the metric change (`routing.prefer_lan_default`) needs Administrator. Without it the tool
still runs and the proxies are still correct; other apps may just leak out over Wi-Fi. `cust.py`
never needs Admin because it only sets environment variables for a child process tree.

## Conventions

- **ASCII-only in runtime `print()`.** Console codepages (`cp1252`) raise `UnicodeEncodeError` on
  accented text. Comments and docstrings may use Vietnamese; user-facing runtime output may not.
- **Windows-only by design.** `core/netdetect.py` shells out to `netsh wlan`, PowerShell WinRT
  radio APIs, `Set-NetIPInterface` and `IsUserAnAdmin()`, and it parses **English** `netsh` output
  (`Software`, `On/Off`, `Name`, `SSID`). A non-English Windows breaks that parsing.
- Run Python through `.venv\Scripts\python.exe` directly rather than activating the venv.
- `config.yaml` may hold a Wi-Fi password — do not commit or paste it.
- GUI colors come only from the `P` palette in `guiapp/app.py`, set by role through `self._paint()`
  (never a raw hex in a widget). `DESIGN.md` documents the Slate Dark system and its contrast rules.
- `guiapp/config_editor.py` edits `config.yaml` in place without destroying comments or layout;
  keep it that way rather than round-tripping through a YAML dump.

## config.yaml traps

- Never put `172.16.0.0/12` in `launcher.no_proxy` — that is the CUS Wi-Fi subnet, and excluding it
  sends CUS traffic direct instead of through the proxy.
- Keep internal web/API on LAN with **domain suffixes** (`.corp`, `.lgit.local`) in
  `launcher.no_proxy`; every tool honours those.
- Databases (psql/mysql/sqlcmd/JDBC) are raw TCP, ignore `HTTP_PROXY`, and therefore use LAN
  automatically. They need no `no_proxy` entry.
