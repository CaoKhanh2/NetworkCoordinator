# NetworkCoordinator

Định tuyến mạng **theo từng ứng dụng** trên Windows khi máy nối **đồng thời LAN và Wi-Fi**:

- **Một trình duyệt riêng** đi Internet qua **Wi-Fi (mạng CUS)** — qua SOCKS5 proxy.
- **Các CLI/dev tool bạn chọn** (Claude Code, Codex, git, curl...) đi Internet qua **CUS** — qua HTTP proxy, chạy trong một **"CUST shell"** riêng.
- **Mọi thứ còn lại** (app khác, **database**, **web/API nội bộ**) vẫn đi qua **LAN / mạng công ty (LGIT)**.

Cơ chế: proxy local **bind outbound socket vào source IP của card Wi-Fi**. Client (trình duyệt / CLI) được trỏ vào proxy nên traffic của nó đi ra Wi-Fi; phần còn lại của máy không bị ảnh hưởng. Có **hai listener**:

| Listener | Cổng | Dùng cho | Vì sao |
|---|---|---|---|
| SOCKS5 | 1080 | Trình duyệt (Chrome/Edge) | Chromium remote-DNS qua SOCKS |
| HTTP CONNECT | 1081 | Claude Code, Codex, git, curl... | Các tool này **chỉ đọc `HTTP_PROXY`/`HTTPS_PROXY`**, **không hỗ trợ SOCKS** (Claude Code), hoặc SOCKS5 không ổn định trên Windows (Codex) |

> ⚠️ **Máy do công ty quản lý:** hãy **xin phép IT trước khi dùng**. Tool chạy dạng **script `.py` minh bạch** để IT đọc/audit/whitelist. Không đóng gói `.exe`, không né tránh phần mềm bảo mật. EDR vẫn có thể ghi nhận hành vi mạng của `python.exe` — đó là điều bình thường, tool không tìm cách che giấu.

---

## 0. Cách nhanh nhất — GUI (`gui.py`)

Không cần nhớ lệnh terminal: chạy giao diện desktop (Tkinter, có sẵn trong Python):

```bash
.venv\Scripts\pythonw.exe gui.py
```

GUI cho: trạng thái LAN/Wi-Fi IP + proxy sống, sửa nhanh vài trường `config.yaml` (SSID, mật khẩu, trình duyệt, ẩn danh, ưu tiên LAN), nút **Khởi động (mở browser)** / **Khởi động (serve)** / **Dừng**, và nút mở **CUST Shell / Claude / Codex / kiểm tra egress**.

**Chạy trình duyệt song song với Claude Code / Codex:** dùng chế độ **Serve** (chỉ chạy 2 proxy, không tự mở browser) rồi bấm **"Mở trình duyệt (thường)"** hoặc **"Mở trình duyệt (ẩn danh)"** — mỗi lần bấm mở một cửa sổ `browser.py` độc lập, không gắn vòng đời với proxy của GUI, nên đóng browser đó **không** làm dừng proxy hay ngắt claude/codex đang chạy. Có thể bấm nhiều lần để mở nhiều cửa sổ (thường + ẩn danh cùng lúc). Trình duyệt dùng loại (Chrome/Edge) đang chọn ở "Cấu hình nhanh".

> Nút **"Khởi động (mở browser)"** ở trên vẫn còn (mở 1 browser gắn liền vòng đời proxy — đóng nó là dừng luôn proxy) — chỉ nên dùng khi CHỈ cần browser, không cần chạy claude/codex song song. Muốn chạy song song thì luôn dùng **Serve** + nút "Mở trình duyệt".

Không có Admin: GUI vẫn chạy được (SOCKS/HTTP proxy hoạt động bình thường), chỉ `routing.prefer_lan_default` không áp dụng được — có nút **"Chạy lại với quyền Admin"** để mở lại cửa sổ mới với quyền cao hơn.

## 1. Yêu cầu

- **Windows 10/11**
- **Python 3.8+** (khuyến nghị quản lý bằng [uv](https://docs.astral.sh/uv/))
- Dependencies: `psutil`, `pyyaml` (xem `requirements.txt`)
- **Quyền Administrator** khi bật `routing.prefer_lan_default` (xem mục 6)

## 2. Cài đặt

Dùng **uv** (khuyến nghị):

```bash
cd D:\NetworkCoordinator
uv python install 3.12
uv sync                 # hoặc: uv sync --native-tls  nếu mạng có SSL inspection
```

> Nếu mạng công ty có **SSL inspection** (lỗi `invalid peer certificate: UnknownIssuer`), thêm cờ `--native-tls`:
> `uv add psutil pyyaml --native-tls`

Hoặc dùng **pip** thuần:

```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

## 3. Cấu hình (`config.yaml`)

Tất cả tham số gộp trong `config.yaml`:

```yaml
wifi:
  ssid: "VH_P1_CUST"     # SSID mạng CUS muốn dùng
  password: ""           # để trống nếu máy đã có profile Wi-Fi; điền nếu chưa
  interface: "Wi-Fi"     # tên adapter Wi-Fi
  bind_ip: ""            # để trống -> tự dò IPv4 của card Wi-Fi

proxy:
  listen_host: "127.0.0.1"
  listen_port: 1080          # SOCKS5 (browser)
  http_port: 1081            # HTTP CONNECT (Claude Code / CLI tool)
  dns_over_wifi: false       # (tùy chọn) gửi DNS ra Wi-Fi; mặc định tắt
  dns_servers: ["1.1.1.1", "8.8.8.8"]

routing:
  prefer_lan_default: true   # ép LAN/công ty thành đường mặc định (CẦN ADMIN)
  lan_interface: "Ethernet"  # tên card LAN công ty
  wifi_high_metric: 700      # metric tạm đặt cho Wi-Fi

browser:
  type: "chrome"         # chrome | edge
  incognito: true        # Chrome: --incognito | Edge: --inprivate
  path: ""               # để trống -> tự dò đường dẫn cài đặt mặc định
  profile_dir: ""        # để trống -> tạo profile tạm, tự xóa khi thoát

launcher:                # cho cust.py (mở CUST shell/tool)
  shell: ""              # để trống -> tự chọn pwsh > powershell > cmd
  no_proxy:              # dích KHÔNG đi qua proxy CUS (đi thẳng -> LGIT)
    - "localhost"
    - "127.0.0.1"
    - "::1"
    - "10.0.0.0/8"       # LGIT / LAN công ty
    - "192.168.0.0/16"
    # >>> THÊM domain suffix nội bộ công ty vào đây để web/API nội bộ đi LGIT:
    # - ".lgit.local"
    # - ".corp"
  apps:                  # cho 'cust <app>'
    claude: "claude"
    codex: "codex"
```

> 🔒 `config.yaml` có thể chứa **mật khẩu Wi-Fi** → đừng commit / chia sẻ.

> ⚠️ **`NO_PROXY` — hai cạm bẫy:**
> - **KHÔNG** thêm `172.16.0.0/12` vào `no_proxy`: đó là subnet **Wi-Fi CUS** (172.16.20.x), không phải LGIT. Thêm vào sẽ khiến traffic CUS đi thẳng thay vì qua proxy.
> - Để giữ **web/API nội bộ** trên LGIT, hãy dùng **domain suffix** (dạng `.tên`) — vì đó là cách mọi tool (curl/Node/Python) đều tôn trọng. `database` (psql/mysql/sqlcmd/JDBC) là **raw TCP**, không đọc `HTTP_PROXY` nên **tự đi LGIT**, không cần khai báo.

## 4. Chế độ trình duyệt (như cũ)

**Chạy** (mở terminal **Run as Administrator**):

```bash
cd D:\NetworkCoordinator
.venv\Scripts\python.exe coordinator.py --config config.yaml
```

Tool sẽ tự động:
1. Bật radio Wi-Fi nếu đang tắt + kết nối SSID CUS (dùng password nếu cần).
2. Nâng metric Wi-Fi → **LAN/công ty thành đường mặc định**.
3. Chạy SOCKS5 (1080) + HTTP proxy (1081) bind vào IP Wi-Fi.
4. Mở trình duyệt (Chrome/Edge, có thể ẩn danh) trỏ vào SOCKS5.

**Dừng:** đóng cửa sổ trình duyệt **hoặc** nhấn `Ctrl+C`. Tool **tự dọn**: đóng đúng cửa sổ nó mở, dừng proxy, **trả metric Wi-Fi về `automatic`** → máy về nguyên trạng.

### Override nhanh bằng CLI

```bash
... coordinator.py --browser edge --no-incognito
... coordinator.py --wifi-ip 172.16.20.50     # ép cứng IP Wi-Fi
```

## 5. Dùng Claude Code / CLI tool qua mạng CUS

Ý tưởng: chạy **serve mode** để giữ 2 proxy sống, rồi mở một **CUST shell** đã cắm sẵn biến môi trường proxy — mọi tool gõ trong shell đó đi CUS; phần còn lại của máy vẫn LGIT.

**Bước 1 — chạy serve mode** (terminal **Run as Administrator**), giữ mở:

```bash
.venv\Scripts\python.exe coordinator.py --serve
# -> SOCKS5 127.0.0.1:1080 (browser) | HTTP 127.0.0.1:1081 (CLI), giữ đến Ctrl+C
```

**Bước 2 — mở CUST shell** (terminal thường, **không cần admin**), rồi làm việc trong đó:

```bash
.venv\Scripts\python.exe cust.py check     # test: fetch ipify qua proxy -> egress CUS
.venv\Scripts\python.exe cust.py shell      # mở shell đã cắm HTTP_PROXY/HTTPS_PROXY/NO_PROXY
# Trong CUST shell:
claude                                       # Claude Code chạy qua CUS
codex
curl https://api.ipify.org
```

Cách khác không cần mở shell riêng:

```bash
.venv\Scripts\python.exe cust.py claude              # chạy app trong launcher.apps
.venv\Scripts\python.exe cust.py run -- curl https://api.ipify.org
.venv\Scripts\python.exe cust.py env                 # in các dòng set biến để source tay
```

> `cust.py` là **env theo từng tiến trình** — chỉ cây tiến trình con đi CUS, đóng shell là hết. Không đụng cấu hình hệ thống, không cần admin (chỉ `coordinator --serve` cần admin cho việc đổi metric).

### Quy tắc vận hành (quan trọng)

> **CUST shell = tool cần Internet** (Claude Code, Codex, git, npm...).
> **Shell thường = việc nội bộ / DB.**

- **Database** (psql/mysql/sqlcmd/JDBC): raw TCP, **không** đọc `HTTP_PROXY` → **tự đi LGIT** dù chạy trong CUST shell. Chạy ở đâu cũng được.
- **Web/API nội bộ**: cho vào `launcher.no_proxy` (domain suffix) để đi LGIT ngay cả khi gọi từ CUST shell. Tool nào **không** tôn trọng `NO_PROXY` thì nên gọi ở shell thường.

### Đăng nhập Claude Code / Codex (OAuth)

Trang đăng nhập mở ở **trình duyệt mặc định** của máy (đang trên **LAN**, có thể bị chặn). Hai cách xử lý:

- **(a)** Dùng API key để bỏ qua OAuth: đặt `ANTHROPIC_API_KEY` trong CUST shell trước khi chạy `claude`.
- **(b)** Copy URL đăng nhập mà CLI in ra, **dán vào cửa sổ trình duyệt CUS** (do `coordinator` mở) để hoàn tất — callback `127.0.0.1` vẫn chạy đúng (đã nằm trong `NO_PROXY`).

> Ưu điểm: traffic qua CUS **không bị SSL-inspection của LGIT** nên Claude Code **không cần** `NODE_EXTRA_CA_CERTS`.

## 6. Tại sao cần quyền Admin (về `routing`)

Khi Wi-Fi CUS vừa kết nối, Windows thường **tự chọn Wi-Fi làm đường mặc định** (interface metric thấp hơn). Khi đó **mọi app sẽ đi ra CUS** — ngược với mong muốn.

Để "app khác → công ty, chỉ client-proxy → CUS", **LAN phải là đường mặc định**. Tool đạt điều này bằng cách **tạm nâng interface metric của Wi-Fi** (đảo ngược được, tự trả về khi thoát). Thao tác đổi metric **cần quyền Administrator**.

Nếu chạy không có admin: tool cảnh báo và bỏ qua bước này — lúc đó app khác có thể vẫn đi CUS (client-proxy thì vẫn đúng CUS).

> Tool **KHÔNG** sửa default gateway hay route table thủ công. Chỉ điều chỉnh độ ưu tiên interface (metric), và khôi phục khi thoát.

## 7. Kiểm chứng đang chạy đúng

- App thường (mặc định) đi LAN:
  ```bash
  .venv\Scripts\python.exe -c "import socket; s=socket.socket(); s.connect(('1.1.1.1',443)); print(s.getsockname()[0])"
  ```
  → in ra IP **LAN** (vd `10.114.119.x`).
- CLI/browser qua proxy đi Wi-Fi: chạy `cust.py check`, hoặc trong CUST shell `curl https://api.ipify.org`. Bằng chứng chắc chắn nhất là `netstat`:
  ```bash
  netstat -ano | findstr :443
  #   kết nối CLI/browser proxy -> Local Address = 172.16.20.x (CUS)
  #   kết nối DB / app khác      -> Local Address = 10.114.x    (LGIT)
  ```
- Bảng route **không** bị sửa thủ công (`route print` trước/sau giống nhau, trừ metric tự khôi phục).

## 8. Lưu ý quan trọng

- **DNS/Internet ngoài qua mạng công ty có thể bị giới hạn.** Khi LAN là mặc định, app **không** đi qua proxy sẽ dùng DNS công ty — có thể chặn/timeout với tên miền ngoài (chính sách công ty, **không** phải lỗi tool). App nào cần Internet mở thì trỏ vào proxy CUS (browser: `socks5://127.0.0.1:1080`; CLI: `HTTP_PROXY=http://127.0.0.1:1081` qua `cust.py`).
- **DNS của proxy:** hiện resolve qua resolver hệ thống (khi Wi-Fi lên, DNS của Wi-Fi thường trả lời được). Nếu thấy resolve chậm/sai trong CUST shell, bật `proxy.dns_over_wifi: true` để gửi DNS ra Wi-Fi tới `dns_servers`.
- **Tự hồi phục khi Wi-Fi rớt.** Coordinator giám sát Wi-Fi mỗi ~5 giây, **tự kết nối lại** + **cập nhật IP mới cho cả 2 proxy ngay** (không restart). Trình duyệt/CLI báo lỗi tạm vài giây rồi tự chạy lại.
- **IP Wi-Fi đổi theo DHCP:** proxy đọc IP hiện tại động qua một callable nên IP đổi không cần restart.
- **DNS của trình duyệt:** Chromium với `socks5://` mặc định **remote DNS** → DNS trình duyệt cũng đi Wi-Fi.

## 9. Xử lý sự cố

| Triệu chứng | Nguyên nhân & cách xử lý |
|---|---|
| `cust.py` báo `khong ket noi duoc HTTP proxy 127.0.0.1:1081` | Chưa chạy `coordinator.py --serve` (hoặc đã Ctrl+C). Mở serve mode ở terminal admin rồi thử lại. |
| Claude Code / Codex vẫn không ra được mạng trong CUST shell | Đảm bảo chạy qua `cust.py` (đã cắm `HTTP_PROXY`). Nhớ: các tool này **không dùng SOCKS** — phải qua HTTP proxy 1081, không phải 1080. |
| Web/API nội bộ bị lỗi khi gọi từ CUST shell | Chưa nằm trong `launcher.no_proxy` → đang bị đẩy qua proxy CUS. Thêm domain suffix nội bộ vào `no_proxy`, hoặc gọi ở shell thường. |
| `ERR_PROXY_CONNECTION_FAILED` trên trình duyệt | Proxy chưa chạy. Dùng `coordinator.py` (tự bật proxy) thay vì chạy `browser.py` một mình. |
| `WinError 10048 ... bind ... 1080/1081` | Cổng đang bận (tool cũ còn chạy). Đóng tiến trình cũ hoặc đổi `proxy.listen_port` / `proxy.http_port`. |
| `netsh connect ... 0x80342002` | Radio Wi-Fi đang tắt (Software Off). Tool **tự bật lại**; nếu không được, bật Wi-Fi trong Quick Settings. |
| Mạng CUS rớt giữa chừng | Tool **tự nối lại + cập nhật IP** (giám sát mỗi ~5s). Nếu rớt liên tục: kiểm tín hiệu, hoặc điền `wifi.password` để tự tạo lại profile. |
| App khác vẫn đi CUS | Chưa chạy bằng quyền **Administrator** → không đổi được metric. Mở lại terminal as Admin. |
| `UnicodeEncodeError` / `cp1252` | Console cũ. Thông báo runtime đã để ASCII-only; nếu tự sửa code, tránh ký tự có dấu trong `print()`. |
| Cài dep lỗi SSL (`UnknownIssuer`) | Mạng có SSL inspection → dùng `uv ... --native-tls`. |

## 10. Cấu trúc thư mục

Logic thật nằm trong 2 package **`core/`** (mạng: proxy, dò adapter, browser, orchestration) và **`guiapp/`** (giao diện Tkinter). Các file cùng tên ở **thư mục gốc** (`coordinator.py`, `cust.py`, `browser.py`, `proxy.py`, `httpproxy.py`, `netdetect.py`, `gui.py`) chỉ là **"lối vào" mỏng** (vài dòng, re-export + gọi `main()`) — giữ để mọi lệnh/shortcut cũ (`python coordinator.py`, `python cust.py claude`, file `.cmd`, hàm PowerShell `$PROFILE`...) tiếp tục chạy y nguyên, không cần sửa gì bên ngoài repo.

```
D:\NetworkCoordinator\
├── core\                      # package logic mạng — import bằng `from core import coordinator, ...`
│   ├── coordinator.py            # orchestration: detect -> (metric) -> proxy(s) -> browser/serve -> cleanup
│   ├── proxy.py                  # SOCKS5 proxy + open_upstream (bind outbound vào source IP Wi-Fi)
│   ├── httpproxy.py              # HTTP CONNECT + absolute-form proxy (cho Claude Code / CLI) — dùng chung open_upstream
│   ├── cust.py                   # launcher: mở CUST shell/tool cắm sẵn HTTP_PROXY (không cần admin)
│   ├── netdetect.py              # dò adapter/IP, connect Wi-Fi, bật radio, đổi/khôi phục metric
│   └── browser.py                # launch Chrome/Edge với proxy + profile riêng (+ ẩn danh)
├── guiapp\                    # package giao diện Tkinter — xem mục 0
│   ├── app.py                    # cửa sổ chính (App), chỉ lo dựng UI + nối các phần dưới lại
│   ├── controller.py              # ProxyController/StatusPoller (chạy coordinator.run() nền) + đường dẫn
│   └── config_editor.py          # sửa nhanh vài trường config.yaml không phá comment/bố cục file
├── coordinator.py             # lối vào mỏng -> core/coordinator.py
├── gui.py                     # lối vào mỏng -> guiapp/app.py
├── proxy.py                   # lối vào mỏng -> core/proxy.py
├── httpproxy.py               # lối vào mỏng -> core/httpproxy.py
├── cust.py                    # lối vào mỏng -> core/cust.py
├── netdetect.py               # lối vào mỏng -> core/netdetect.py
├── browser.py                 # lối vào mỏng -> core/browser.py
├── config.yaml                # cấu hình gộp (có thể chứa mật khẩu — không chia sẻ)
├── requirements.txt           # psutil, pyyaml
├── pyproject.toml             # cho uv
└── README.md
```

## 11. Chạy từng module độc lập (debug)

```bash
.venv\Scripts\python.exe netdetect.py                          # in IP Wi-Fi/LAN, SSID
.venv\Scripts\python.exe proxy.py --bind-ip 172.16.20.50       # chỉ chạy SOCKS5
.venv\Scripts\python.exe httpproxy.py --bind-ip 172.16.20.50   # chỉ chạy HTTP proxy
.venv\Scripts\python.exe browser.py --browser chrome --incognito
.venv\Scripts\python.exe coordinator.py --serve                # 2 proxy + monitor, không mở browser
```

> ⚠️ `browser.py` / `httpproxy.py` chạy **một mình** chỉ *mở client* hoặc *listener*; chúng **không** tự lo phần Wi-Fi/metric. Muốn dùng đầy đủ thì chạy `coordinator.py` (browser mode) hoặc `coordinator.py --serve` (cho CLI).

> 🛠️ **Sửa code:** logic thật nằm trong `core/<tên>.py` (và `guiapp/` cho GUI) — sửa ở đó. Các file cùng tên ở gốc chỉ là lối vào mỏng, không có logic để sửa (xem mục 10).

## 12. Chạy trên một máy Windows khác

**Được**, nhưng chỉ trên **máy Windows** và phải làm vài bước setup — không copy nguyên xi là chạy.

### Vì sao chỉ Windows
`netdetect.py` dùng toàn công cụ Windows, không có bản tương đương sẵn trên hệ khác:
- `netsh wlan` (nối Wi-Fi, xem SSID, tạo profile)
- PowerShell + **WinRT Radio API** (bật lại radio khi Software Off)
- `Set-NetIPInterface` / `Find-NetRoute` (đổi/khôi phục metric)
- `ctypes.windll.shell32.IsUserAnAdmin()` (kiểm tra quyền admin)

→ Mang sang **macOS/Linux sẽ không chạy** trừ khi viết lại `netdetect.py`.

### Các bước

```bash
# 1. Copy FILE NGUỒN (KHÔNG copy thư mục .venv — đường dẫn tuyệt đối sẽ hỏng):
#    coordinator.py  proxy.py  httpproxy.py  cust.py  netdetect.py  browser.py
#    config.yaml  requirements.txt  pyproject.toml

# 2. Tạo venv mới + cài dep trên máy đích
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
#   Nếu mạng có SSL inspection (UnknownIssuer): uv add psutil pyyaml --native-tls

# 3. Dò tên adapter / IP / SSID trên máy mới
.venv\Scripts\python.exe netdetect.py
netsh wlan show interfaces        # xem đúng tên ở dòng "Name"

# 4. Sửa config.yaml cho máy này (bảng dưới), rồi chạy (ADMIN nếu prefer_lan_default)
.venv\Scripts\python.exe coordinator.py --config config.yaml
```

### Trong `config.yaml` cần chỉnh theo máy mới

| Khóa | Lý do phải đổi |
|---|---|
| `wifi.ssid` | SSID Wi-Fi đích ở máy/nơi đó |
| `wifi.password` | Nếu máy mới **chưa từng** nối SSID này → phải điền để tool tự tạo profile |
| `wifi.interface` | Mặc định `"Wi-Fi"`; máy khác có thể là `"WiFi"`, `"Wi-Fi 2"`... → lấy từ `netsh wlan show interfaces` |
| `routing.lan_interface` | Tên card LAN; mặc định `"Ethernet"` |
| `routing.wifi_high_metric` | 700 thường ổn; chỉ chỉnh nếu LAN chưa thành default route |
| `launcher.no_proxy` | Thêm domain suffix nội bộ của công ty để web/API nội bộ đi LGIT |

### Điều kiện & cạm bẫy

- Máy mới phải **có card Wi-Fi** (và Ethernet nếu muốn tách 2 luồng). Không có radio Wi-Fi → `enable_wifi_radio` báo lỗi.
- Cần **quyền Administrator** nếu để `prefer_lan_default: true`. Không admin thì tool vẫn chạy nhưng chỉ cảnh báo, app khác có thể vẫn đi Wi-Fi.
- ⚠️ **Windows không phải tiếng Anh:** code đọc output `netsh` bằng từ khóa tiếng Anh (`Software`, `On/Off`, `Name`, `SSID`). Windows ngôn ngữ khác có thể làm phần parse này sai → phải sửa `netdetect.py`.
- **Chrome/Edge** phải được cài (tool tự dò ở đường dẫn cài mặc định; hoặc điền `browser.path`).
