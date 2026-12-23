# NetworkCoordinator

Per-application network routing on Windows when the machine is connected to **LAN and Wi-Fi at the same time**:

- **A dedicated browser** reaches the Internet over **Wi-Fi (the CUS network)** through a SOCKS5 proxy.
- **CLI/dev tools you choose** (Claude Code, Codex, git, curl...) reach the Internet over **CUS** through an HTTP proxy, inside a **CUST shell**.
- **Everything else** (other apps, **databases**, **internal web/API**) keeps using the **corporate LAN (LGIT)**.

How it works: a local proxy **binds its outbound socket to the Wi-Fi adapter's source IP**. Clients pointed at the proxy leave via Wi-Fi; the rest of the machine is untouched. There are **two listeners**:

| Listener | Port | Used by | Why |
|---|---|---|---|
| SOCKS5 | 1080 | Browsers (Chrome/Edge) | Chromium does remote DNS over SOCKS |
| HTTP CONNECT | 1081 | Claude Code, Codex, git, curl... | These tools **only read `HTTP_PROXY`/`HTTPS_PROXY`**. Claude Code has **no SOCKS support**, and SOCKS5 is unreliable for Codex on Windows |

> **Company-managed machine:** ask IT before using this. The tool ships as **plain `.py` scripts** that IT can read, audit and whitelist. It is not packaged as an `.exe` and does not try to evade security software. EDR may log the network activity of `python.exe`; that is expected and the tool does not hide it.

---

## Quick Start

### 1. Install

```bash
cd D:\NetworkCoordinator
uv python install 3.12
uv sync                 # add --native-tls if the network does SSL inspection (UnknownIssuer)
```

Without uv: `python -m venv .venv` then `.venv\Scripts\pip install psutil pyyaml`.

### 2. Use the GUI (recommended)

```bash
.venv\Scripts\pythonw.exe gui.py      # or double-click gui.vbs
```

1. Check the headline at the top. It reads **"Ready: launched tools leave via CUS"** when Wi-Fi, both proxies and the default route are all correct.
2. Click **Start serve mode** to run both proxies in the background.
3. Use the **Launch via CUS** row: **Browser** / **Incognito** (each click opens a separate window; closing it keeps the proxies running), **CUST shell**, **Claude**, **Codex**, **Zed**, **VS Code**.
4. Click **Check egress** to confirm traffic really leaves via CUS. The result and time appear next to it.
5. Click **Stop** (or close the window) to stop the proxies and restore the Wi-Fi metric.

**Settings** (SSID, Wi-Fi password, browser, incognito, keep LAN default) is collapsed by default; open it from the **Settings** button. **Start with browser** is the older mode, where one browser is tied to the proxies' lifetime (closing it stops them); use it only when you need nothing but the browser.

Without Admin the GUI still works (both proxies run), but `routing.prefer_lan_default` cannot be applied. A **Relaunch as Admin** button appears in that case. If the proxies are already running in another process (for example `coordinator.py --serve` in a terminal), the GUI says so and lets you launch tools against them.

### 3. Or use the terminal

**Step 1 - serve mode** (terminal **Run as Administrator**, keep it open):

```bash
.venv\Scripts\python.exe coordinator.py --serve
```

**Step 2 - run Claude Code through CUS** (normal terminal, no Admin, any working directory):

```bash
D:\NetworkCoordinator\.venv\Scripts\python.exe D:\NetworkCoordinator\cust.py claude
D:\NetworkCoordinator\.venv\Scripts\python.exe D:\NetworkCoordinator\cust.py check   # test the CUS path
D:\NetworkCoordinator\.venv\Scripts\python.exe D:\NetworkCoordinator\cust.py shell   # shell with the proxy env set
```

### 4. (Optional) type `claude` from anywhere

**Option A - a `.cmd` file** on your PATH, e.g. `C:\Users\LGIT\bin\claude.cmd`:

```bat
@echo off
D:\NetworkCoordinator\.venv\Scripts\python.exe D:\NetworkCoordinator\cust.py claude %*
```

**Option B - PowerShell `$PROFILE`:**

```powershell
function claude { & "D:\NetworkCoordinator\.venv\Scripts\python.exe" "D:\NetworkCoordinator\cust.py" claude @args }
```

Notes:
- Serve mode (or the GUI) must be running before you use `cust.py` / `claude`.
- Databases and internal web/API: run them from a **normal** shell; they do not need `cust.py`.

---

## Requirements

- **Windows 10/11**
- **Python 3.8+** (managed with [uv](https://docs.astral.sh/uv/) recommended)
- Dependencies: `psutil`, `pyyaml` (pinned in `pyproject.toml` / `uv.lock`)
- **Administrator** rights when `routing.prefer_lan_default` is on (see [Why Admin](#why-admin-routing))

## Configuration (`config.yaml`)

All settings live in `config.yaml`:

```yaml
wifi:
  ssid: "VH_P1_CUST"     # CUS network SSID
  password: ""           # empty if Windows already has a saved profile
  interface: "Wi-Fi"     # CUS adapter: Wi-Fi, or a wired one such as "Ethernet 2"
  bind_ip: ""            # empty -> detect the Wi-Fi IPv4

proxy:
  listen_host: "127.0.0.1"
  listen_port: 1080          # SOCKS5 (browser)
  http_port: 1081            # HTTP CONNECT (Claude Code / CLI tools)
  dns_over_wifi: false       # optional: send DNS out over Wi-Fi; off by default
  dns_servers: ["1.1.1.1", "8.8.8.8"]

routing:
  prefer_lan_default: true   # keep the corporate LAN as the default route (NEEDS ADMIN)
  lan_interface: "Ethernet"  # corporate LAN adapter name
  wifi_high_metric: 700      # temporary metric for the CUS interface
  cus_subnet: "172.16.0.0/12" # finds a wired CUS; tells the corporate LAN apart

browser:
  type: "chrome"         # chrome | edge
  incognito: false       # Chrome: --incognito | Edge: --inprivate
  path: ""               # empty -> look in the default install locations
  profile_dir: ""        # empty -> temporary profile, deleted on exit

launcher:                # for cust.py
  shell: ""              # empty -> pwsh > powershell > cmd
  no_proxy:              # destinations that skip the CUS proxy (go direct -> LGIT)
    - "localhost"
    - "127.0.0.1"
    - "::1"
    - "10.0.0.0/8"       # LGIT / corporate LAN
    - "192.168.0.0/16"
    - ".lginnotek.com"   # internal domain suffix -> internal web/API stays on LGIT
  apps:                  # for 'cust <app>'
    claude: "claude"
    codex: "codex"
    zed: "zed"            # close Zed first: a running instance keeps its old env
    vscode: "code"        # close VS Code first, or add --user-data-dir=<folder> for a separate instance
```

> `config.yaml` may hold the **Wi-Fi password**. It is gitignored; do not commit or share it.

> **Two `NO_PROXY` traps:**
> - **Never** add `172.16.0.0/12` to `no_proxy`. That is the **CUS Wi-Fi** subnet (172.16.20.x), not LGIT; adding it sends CUS traffic direct instead of through the proxy.
> - Keep **internal web/API** on LGIT with **domain suffixes** (`.name`), which every tool (curl/Node/Python) honours. **Databases** (psql/mysql/sqlcmd/JDBC) are **raw TCP**, ignore `HTTP_PROXY`, and therefore use LGIT automatically; they need no entry.

## Browser mode

Run from a terminal opened **as Administrator**:

```bash
.venv\Scripts\python.exe coordinator.py --config config.yaml
```

The tool will:
1. Turn the Wi-Fi radio on if it is off and connect to the CUS SSID (using the password if needed).
2. Raise the Wi-Fi metric so the **corporate LAN stays the default route**.
3. Start SOCKS5 (1080) and the HTTP proxy (1081), both bound to the Wi-Fi IP.
4. Open a browser (Chrome/Edge, optionally private) pointed at SOCKS5.

**Stop:** close the browser window **or** press `Ctrl+C`. Cleanup closes the window it opened, stops the proxies and **restores the Wi-Fi metric to `automatic`**.

Quick CLI overrides:

```bash
.venv\Scripts\python.exe coordinator.py --browser edge --no-incognito
.venv\Scripts\python.exe coordinator.py --wifi-ip 172.16.20.50     # force the Wi-Fi IP
```

## Claude Code and other CLI tools over CUS

Run **serve mode** to keep both proxies up, then open a **CUST shell** with the proxy variables set. Every tool started in that shell goes via CUS; the rest of the machine stays on LGIT.

```bash
.venv\Scripts\python.exe coordinator.py --serve      # Admin terminal, keep it open
.venv\Scripts\python.exe cust.py check               # fetch ipify through the proxy
.venv\Scripts\python.exe cust.py shell               # shell with HTTP_PROXY/HTTPS_PROXY/NO_PROXY set
.venv\Scripts\python.exe cust.py claude              # run an app from launcher.apps
.venv\Scripts\python.exe cust.py run -- curl https://api.ipify.org
.venv\Scripts\python.exe cust.py env                 # print the variable lines to set by hand
```

`cust.py` sets environment variables **per process tree**: only its children use CUS, and closing the shell ends it. It changes no system settings and needs no Admin (only `coordinator --serve` needs Admin, for the metric).

### Operating rule

> **CUST shell = tools that need the Internet** (Claude Code, Codex, git, npm...).
> **Normal shell = internal work and databases.**

- **Databases:** raw TCP, so they use LGIT even inside a CUST shell. Run them anywhere.
- **Internal web/API:** add them to `launcher.no_proxy` (domain suffix) so they use LGIT even from a CUST shell. Call tools that ignore `NO_PROXY` from a normal shell.

### VS Code

`cust.py vscode [folder]` (or the **VS Code** button) sets the proxy environment for extensions and terminals, and also passes `--proxy-server` / `--proxy-bypass-list`, because the VS Code window itself ignores `HTTP_PROXY` on Windows. `launcher.no_proxy` applies to both.

An open VS Code would take over the launch and stay on LGIT, so the tool refuses until all its windows are closed. An `http.proxy` value in VS Code's own settings can override the proxy for extensions; leave it empty.

### Signing in to Claude Code / Codex (OAuth)

The sign-in page opens in the machine's **default browser**, which is on the **LAN** and may be blocked. Either:

- **(a)** Use an API key to skip OAuth: set `ANTHROPIC_API_KEY` in the CUST shell before running `claude`.
- **(b)** Copy the sign-in URL the CLI prints and paste it into the **CUS browser window**. The `127.0.0.1` callback still works (it is in `NO_PROXY`).

> Bonus: traffic over CUS is **not SSL-inspected by LGIT**, so Claude Code does **not** need `NODE_EXTRA_CA_CERTS`.

## CUS over a cable

CUS does not have to be Wi-Fi. The tool picks the CUS interface like this:

1. `wifi.interface` names a **wired** adapter (e.g. `"Ethernet 2"`): use it. No SSID, no `netsh wlan`.
2. Wi-Fi is connected to `wifi.ssid`: use Wi-Fi.
3. Wi-Fi is not connected, but a wired adapter has an IP in `routing.cus_subnet`: use that adapter.
4. Otherwise connect Wi-Fi as before.

Both proxies bind to that interface's IP either way, and the GUI shows the transport (`CUS (Wi-Fi: VH_P1_CUST)` or `CUS (LAN: Ethernet 2)`).

| Setup | Metric | Result |
|---|---|---|
| **Dual-NIC:** corporate LAN + CUS (Wi-Fi or cable) | The CUS interface metric is raised (Admin) | Other apps stay on the corporate LAN; proxied tools use CUS |
| **Single-NIC:** only CUS is connected | Left alone | Everything uses CUS anyway; the proxies still run, so "Launch via CUS" keeps working |

If a wired CUS loses its IP (cable unplugged), the proxies refuse new connections until it comes back, then switch to the new IP automatically. The mode (dual or single) is decided at start: plugging the corporate LAN in later needs a restart of the proxies to apply the metric.

## Why Admin (routing)

Right after CUS Wi-Fi connects, Windows usually **makes Wi-Fi the default route** (lower interface metric). Then **every app goes out via CUS**, which is the opposite of what we want.

For "other apps -> LGIT, proxied clients -> CUS", the **LAN must be the default route**. The tool does this by **temporarily raising the Wi-Fi interface metric** (reversible, restored on exit). Changing the metric **requires Administrator**.

Without Admin the tool warns and skips this step; other apps may then still use CUS (proxied clients are still correct).

> The tool **never** edits the default gateway or the route table. It only adjusts interface priority (the metric) and restores it on exit.

## Verify it works

- Normal apps use the LAN:
  ```bash
  .venv\Scripts\python.exe -c "import socket; s=socket.socket(); s.connect(('1.1.1.1',443)); print(s.getsockname()[0])"
  ```
  This prints the **LAN** IP (e.g. `10.114.119.x`).
- Proxied CLI/browser traffic uses Wi-Fi: run `cust.py check`, or `curl https://api.ipify.org` in a CUST shell. The strongest evidence is `netstat`:
  ```bash
  netstat -ano | findstr :443
  #   proxied CLI/browser connections -> Local Address = 172.16.20.x (CUS)
  #   DB / other app connections      -> Local Address = 10.114.x    (LGIT)
  ```
- The route table is **not** edited (`route print` before and after match, apart from the metric, which is restored).

## Important notes

- **Outside DNS/Internet over the corporate network may be restricted.** With the LAN as default, apps **not** using the proxy use the corporate DNS, which may block or time out on outside names. That is company policy, **not** a tool bug. Point apps that need the open Internet at the CUS proxy (browser: `socks5://127.0.0.1:1080`; CLI: `HTTP_PROXY=http://127.0.0.1:1081` via `cust.py`).
- **Proxy DNS:** names resolve through the system resolver (with Wi-Fi up, Wi-Fi's DNS usually answers). If resolution is slow or wrong in a CUST shell, set `proxy.dns_over_wifi: true` to send DNS out over Wi-Fi to `dns_servers`.
- **Self-healing when Wi-Fi drops.** The coordinator checks Wi-Fi every ~5 s, **reconnects**, and **updates both proxies to the new IP immediately** (no restart). Clients see errors for a few seconds, then recover.
- **DHCP IP changes:** the proxies read the current IP through a callable, so an IP change needs no restart.
- **Browser DNS:** Chromium with `socks5://` uses **remote DNS** by default, so browser DNS also goes over Wi-Fi.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `cust.py` says it cannot connect to the HTTP proxy `127.0.0.1:1081` | Serve mode is not running (or was stopped). Start `coordinator.py --serve` in an Admin terminal, or start serve mode in the GUI. |
| Claude Code / Codex still cannot reach the Internet in a CUST shell | Make sure it was started via `cust.py` (which sets `HTTP_PROXY`). These tools **do not use SOCKS**: they need port 1081, not 1080. |
| Internal web/API fails from a CUST shell | It is not in `launcher.no_proxy`, so it is being sent through the CUS proxy. Add its domain suffix to `no_proxy`, or call it from a normal shell. |
| `ERR_PROXY_CONNECTION_FAILED` in the browser | The proxy is not running. Use `coordinator.py` or the GUI (which start the proxies) instead of running `core.browser` on its own. |
| `WinError 10048 ... bind ... 1080/1081` | The port is busy (an old instance is still running). Stop it, or change `proxy.listen_port` / `proxy.http_port`. |
| `netsh connect ... 0x80342002` | The Wi-Fi radio is off (Software Off). The tool **turns it back on**; if that fails, enable Wi-Fi in Quick Settings. |
| CUS drops mid-session | The tool **reconnects and updates the IP** (checked every ~5 s). If it keeps dropping, check the signal, or fill in `wifi.password` so the profile can be recreated. |
| Other apps still go via CUS | Not running as **Administrator**, so the metric could not change. Reopen the terminal as Admin, or use **Relaunch as Admin** in the GUI. |
| `UnicodeEncodeError` / `cp1252` | Old console codepage. Runtime messages are ASCII-only; if you edit the code, avoid accented characters in `print()`. |
| Installing dependencies fails with SSL (`UnknownIssuer`) | The network does SSL inspection: use `uv ... --native-tls`. |

## Project layout

The real logic lives in two packages: **`core/`** (networking) and **`guiapp/`** (the Tkinter GUI). Three thin entry points stay at the repo root so existing commands and shortcuts keep working.

```
D:\NetworkCoordinator\
├── core\
│   ├── coordinator.py     # orchestration: detect -> metric -> proxies -> browser/serve -> cleanup
│   ├── proxy.py           # SOCKS5 proxy + open_upstream (binds outbound to the Wi-Fi source IP)
│   ├── httpproxy.py       # HTTP CONNECT + absolute-form proxy (for CLI tools), reuses open_upstream
│   ├── cust.py            # CUST shell/tool launcher with HTTP_PROXY set (no Admin)
│   ├── netdetect.py       # adapter/IP discovery, Wi-Fi connect, radio enable, metric set/restore
│   └── browser.py         # launch Chrome/Edge with the proxy and a separate profile
├── guiapp\
│   ├── app.py             # main window: builds the UI and wires the parts together
│   ├── controller.py      # ProxyController / StatusPoller (runs coordinator.run() in the background)
│   └── config_editor.py   # edits a few config.yaml fields without destroying comments or layout
├── coordinator.py         # entry point -> core/coordinator.py (main CLI)
├── cust.py                # entry point -> core/cust.py (keep: external shortcuts call this path)
├── gui.py                 # entry point -> guiapp/app.py (used by gui.vbs and "Relaunch as Admin")
├── gui.vbs                # starts the GUI without a console window
├── config.yaml            # all settings (may hold the Wi-Fi password; gitignored)
├── pyproject.toml, uv.lock
├── PRODUCT.md             # product context for design work
└── README.md
```

## Run one module on its own (debugging)

```bash
.venv\Scripts\python.exe -m core.netdetect                          # print Wi-Fi/LAN IP, SSID
.venv\Scripts\python.exe -m core.proxy --bind-ip 172.16.20.50       # SOCKS5 only
.venv\Scripts\python.exe -m core.httpproxy --bind-ip 172.16.20.50   # HTTP proxy only
.venv\Scripts\python.exe -m core.browser --browser chrome --incognito
.venv\Scripts\python.exe coordinator.py --serve                     # both proxies + monitor, no browser
```

> Run on their own, `core.browser` and `core.httpproxy` only open a client or a listener; they do **not** handle Wi-Fi or the metric. For the full flow use `coordinator.py` (browser mode) or `coordinator.py --serve` (CLI tools).

## Running on another Windows machine

Possible, but **Windows only**, and it needs a few setup steps.

### Why Windows only

`core/netdetect.py` relies on Windows tools with no direct equivalent elsewhere:
- `netsh wlan` (connect Wi-Fi, read SSID, create profiles)
- PowerShell + the **WinRT Radio API** (turn the radio back on after Software Off)
- `Set-NetIPInterface` / `Find-NetRoute` (set/restore the metric)
- `ctypes.windll.shell32.IsUserAnAdmin()` (Admin check)

### Steps

```bash
# 1. Copy the source (NOT the .venv folder; its absolute paths would break):
#    core\  guiapp\  coordinator.py  cust.py  gui.py  gui.vbs  config.yaml  pyproject.toml  uv.lock

# 2. Create the environment on the target machine
uv sync                                   # or: python -m venv .venv && .venv\Scripts\pip install psutil pyyaml

# 3. Find the adapter name / IP / SSID on the new machine
.venv\Scripts\python.exe -m core.netdetect
netsh wlan show interfaces                # the exact name is on the "Name" line

# 4. Edit config.yaml for this machine (table below), then run (as Admin if prefer_lan_default)
.venv\Scripts\python.exe coordinator.py --config config.yaml
```

| Key | Why it may need changing |
|---|---|
| `wifi.ssid` | The target Wi-Fi SSID at that site |
| `wifi.password` | Required if the machine has **never** joined this SSID, so the tool can create the profile |
| `wifi.interface` | Default `"Wi-Fi"`; other machines may use `"WiFi"`, `"Wi-Fi 2"`... (see `netsh wlan show interfaces`) |
| `routing.lan_interface` | LAN adapter name; default `"Ethernet"` |
| `routing.wifi_high_metric` | 700 is usually fine; change it only if the LAN does not become the default route |
| `launcher.no_proxy` | Add the company's internal domain suffixes so internal web/API stays on LGIT |

### Requirements and traps

- The machine needs a **Wi-Fi adapter** (and Ethernet to split the two paths). Without a Wi-Fi radio, `enable_wifi_radio` fails.
- **Administrator** is needed when `prefer_lan_default: true`. Without it the tool still runs but only warns; other apps may still use Wi-Fi.
- **Non-English Windows:** the code parses `netsh` output using English keywords (`Software`, `On/Off`, `Name`, `SSID`). Other display languages can break this parsing, which then needs changes in `core/netdetect.py`.
- **Chrome or Edge** must be installed (found in the default install paths, or set `browser.path`).
