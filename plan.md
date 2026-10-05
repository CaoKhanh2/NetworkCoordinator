# Plan: NetworkCoordinator — định tuyến mạng theo từng process

## 1. Mục tiêu

Cho một máy Windows kết nối đồng thời **LAN** và **Wi-Fi**:

- Cho **một browser cụ thể** đi ra Internet qua **Wi-Fi**.
- Mọi ứng dụng khác giữ nguyên, vẫn đi qua **LAN**.
- **Không** đụng tới default gateway / routing table / cấu hình toàn máy.

Cơ chế: một **SOCKS5 proxy local** bind outbound socket vào **source IP của card Wi-Fi**; browser được cấu hình trỏ vào proxy này. Đây là điểm cốt lõi — proxy không tự đi ra Wi-Fi, mà phải bind source IP thì OS mới chọn đường ra Wi-Fi.

## 2. Ràng buộc & non-goals (đọc trước khi code)

- **KHÔNG** sửa default gateway, route, metric, hay bất kỳ cấu hình mạng cấp hệ thống nào.
- **KHÔNG** làm bất cứ điều gì để ẩn/né phần mềm bảo mật (không obfuscate, không ký số để qua mặt, không đóng gói `.exe`, không thêm AV exclusion, không fileless). Tool chạy **dạng script `.py` minh bạch** để IT có thể đọc và whitelist.
- Nếu là máy do công ty quản lý: README phải ghi rõ khuyến nghị **xin phép IT** trước khi dùng.
- Mọi thay đổi đều phải **tự dọn** khi thoát (kill proxy + browser process). Vì không đổi cấu hình hệ thống nên không cần "restore" gì thêm.

## 3. Tech stack

- Python 3.8+ (cần `asyncio`).
- `psutil` cho phần dò adapter/IP (dependency duy nhất; phần proxy lõi dùng stdlib).
- Chạy trực tiếp: `python coordinator.py ...`. **Không đóng gói.**

## 4. Cấu trúc thư mục

```
networkcoordinator/
├── coordinator.py        # CLI orchestration: detect -> proxy -> browser -> cleanup
├── proxy.py              # SOCKS5 proxy bind outbound vào source IP
├── netdetect.py          # dò LAN/Wi-Fi adapter và IPv4
├── browser.py            # launch Chrome/Edge/Firefox với proxy + profile riêng
├── requirements.txt      # psutil
└── README.md             # cách dùng + lưu ý policy IT
```

## 5. Đặc tả từng module

### 5.1 `proxy.py` — SOCKS5 proxy

- Lắng nghe trên `127.0.0.1:<port>` (mặc định 1080).
- SOCKS5 no-auth. Hỗ trợ command **CONNECT**; address type IPv4 (0x01), domain (0x03 → remote DNS, proxy tự resolve), IPv6 (0x04).
- **Điểm mấu chốt** — mọi kết nối ra ngoài phải bind vào source IP Wi-Fi:
  ```python
  remote_reader, remote_writer = await asyncio.open_connection(
      host=host, port=port,
      local_addr=(wifi_ip, 0),
      family=socket.AF_INET,   # khớp family với wifi_ip (v4/v6)
  )
  ```
- Relay 2 chiều bằng `asyncio` (đọc/ghi 64KB/lần, đóng socket khi 1 phía EOF).
- API: `async def run_proxy(listen_host, listen_port, bind_ip) -> Server`.
- **Lưu ý DNS:** kết nối TCP chắc chắn ra Wi-Fi, nhưng query DNS do resolver hệ thống xử lý có thể đi LAN. Ghi chú việc này trong code; coi như đủ cho mục tiêu hiện tại, để mở hướng nâng cấp (gửi DNS từ socket đã bind) nếu cần sau.

### 5.2 `netdetect.py` — dò adapter

- `list_adapters() -> list[{name, ipv4, is_up}]` dựa trên `psutil.net_if_addrs()` + `net_if_stats()`.
- Bỏ qua địa chỉ APIPA (`169.254.*`) và loopback.
- `find_wifi_ip(hint="Wi-Fi") -> str`: trả IPv4 của interface có tên chứa `hint` (case-insensitive). Cho phép override bằng tham số.
- `find_lan_ip()`: tương tự cho card Ethernet (chỉ để hiển thị/đối chiếu).

### 5.3 `browser.py` — launch browser

- `launch_chrome(proxy="socks5://127.0.0.1:1080", profile_dir)` →
  ```
  chrome.exe --proxy-server="socks5://127.0.0.1:1080"
             --user-data-dir="<profile_dir>"
  ```
  (Edge: `msedge.exe`, cùng cờ.)
- Dò đường dẫn chrome/edge ở các vị trí cài đặt mặc định; cho phép truyền `--browser-path`.
- Trả về `subprocess.Popen` để coordinator quản lý vòng đời.
- Ghi chú: Chromium với `socks5://` mặc định resolve DNS qua proxy (remote DNS) — đúng ý đồ.

### 5.4 `coordinator.py` — orchestration (entry point)

Luồng:
1. Parse args: `--wifi-ip` hoặc `--iface` (mặc định "Wi-Fi"), `--listen` (mặc định `127.0.0.1:1080`), `--browser` (chrome/edge), `--profile-dir`.
2. Nếu không truyền `--wifi-ip` → gọi `netdetect.find_wifi_ip(iface)`.
3. In ra LAN IP / Wi-Fi IP để người dùng xác nhận.
4. Khởi động proxy (chạy trong asyncio task/thread).
5. Launch browser với profile riêng.
6. Chờ tới khi browser đóng **hoặc** `Ctrl+C`.
7. Cleanup: kill browser nếu còn sống, dừng proxy server, thoát sạch.

## 6. Thứ tự triển khai (milestones)

1. `proxy.py` chạy được độc lập, test bằng `curl --socks5-hostname 127.0.0.1:1080 https://ifconfig.me`.
2. `netdetect.py` in đúng IP Wi-Fi/LAN.
3. `browser.py` mở được Chrome với profile riêng + proxy.
4. `coordinator.py` ghép toàn bộ + cleanup.
5. `README.md` + `requirements.txt`.

## 7. Tiêu chí nghiệm thu

- Mở trang "what is my IP" trong **cửa sổ browser dùng proxy** và trong **cửa sổ thường** → hai **IP public khác nhau** (proxy = đường Wi-Fi, thường = LAN).
- Tắt tool → browser đóng, không còn process proxy, mạng máy không thay đổi gì.
- Bảng route hệ thống **không** bị chỉnh sửa trước/sau khi chạy (kiểm bằng `route print`).

## 8. README phải nêu

- Yêu cầu Python 3.8+, `pip install -r requirements.txt`.
- Cách chạy + cách dừng.
- Cảnh báo: trên máy công ty quản lý, **xin phép IT trước**; tool chạy dạng script mở để IT audit/whitelist; EDR vẫn có thể ghi nhận hành vi mạng của `python.exe` (đây là điều bình thường, không tìm cách né).
