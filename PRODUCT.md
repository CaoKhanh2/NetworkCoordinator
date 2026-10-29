# Product

<!-- impeccable:product-schema 1 -->

## Platform

desktop

Windows-only native desktop window (Tkinter/ttk, `guiapp/`). None of `web`/`ios`/`android`/`adaptive` fits; treat platform conventions as Windows desktop.

## Users

A single user: the author, a developer on a corporate (LGIT) Windows laptop connected to the LAN and the CUS Wi-Fi at the same time. They know the internals (SOCKS5 vs HTTP proxy, interface metric, CUS vs LGIT networks), so the UI does not need to teach concepts. The job: start the proxies, confirm traffic will leave via CUS, then launch a browser or Claude/Codex through it, while databases and internal web/API stay on LAN.

## Product Purpose

Per-application network routing without touching the routing table: a local proxy binds outbound sockets to the Wi-Fi source IP, so only clients pointed at it leave via CUS. The GUI wraps `core.coordinator` and `core.cust` so the daily routine (start, verify, launch tools, stop and clean up) needs no terminal commands. Success: at a glance, the user knows whether egress is going out over CUS, and every exit path restores the interface metric.

## Positioning

Not a VPN or a system-wide route changer. Only explicitly launched clients (dedicated browser profile, CUST shell, Claude, Codex) use CUS; everything else on the machine is untouched. The only system change is a temporary, restored Wi-Fi metric bump.

## Operating Context

- Runs beside an editor and terminals during a workday; launched with `.venv\Scripts\pythonw.exe gui.py` (or `gui.vbs`).
- Two modes: browser mode (one browser tied to the proxy lifecycle) and serve mode (proxies only; browsers, CUST shell, Claude and Codex launched in parallel from the GUI).
- Admin is optional: without it the proxies still work, but `routing.prefer_lan_default` cannot apply; the GUI offers a relaunch as Admin.
- Status the user checks: LAN IP, Wi-Fi IP, SSID (expected `VH_P1_CUST`), admin, SOCKS5 :1080 and HTTP :1081 state, egress check.

## Capabilities and Constraints

- Two listeners: SOCKS5 :1080 for Chrome/Edge, HTTP CONNECT :1081 for CLI tools. Pointing a CLI at 1080 is the classic mistake.
- Quick config edits to `config.yaml` (SSID, Wi-Fi password, browser, incognito, prefer-LAN) must keep the file's comments and layout.
- The Wi-Fi password is sensitive and must stay masked and out of logs.
- GUI copy is in **English**. The ASCII-only rule applies to console `print()` (cp1252 console). Widget text can be Unicode, but English keeps both consistent.
- Window must stay **small** so it fits beside an editor/terminal (currently 760x680, min 680x620).
- No extra packages are easy to install (corporate SSL inspection); current UI uses stdlib Tkinter/ttk only.
- Windows-only; `netsh` parsing assumes English Windows.

## Brand Commitments

None. Name: NetworkCoordinator. Network names CUS (Wi-Fi) and LGIT (corporate LAN) are factual terms.

## Evidence on Hand

- `README.md` (usage guide with Quick Start) and `CLAUDE.md` (architecture for agents).
- No screenshots, logo or icon assets exist.

## Product Principles

1. Network truth first: what the user must see is where traffic will leave, and whether it is safe to launch a client now.
2. Never leave the machine altered: every stop/exit path visibly reaches cleanup.
3. Expert user, zero onboarding: dense and direct beats explanatory.
4. Stay out of the way: compact window that lives beside the real work.
