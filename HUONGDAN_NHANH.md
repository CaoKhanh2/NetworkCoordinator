# Hướng dẫn chạy nhanh — NetworkCoordinator

## 0. Dùng GUI (khuyến nghị — khỏi nhớ lệnh)

```bash
.venv\Scripts\pythonw.exe gui.py
```

- Bấm **"Khởi động (serve — chỉ CLI)"** để chạy 2 proxy nền.
- Muốn **vừa mở trình duyệt vừa chạy Claude/Codex song song**: bấm **"Mở trình duyệt (thường)"** hoặc **"Mở trình duyệt (ẩn danh)"** (mở cửa sổ độc lập, đóng nó không ảnh hưởng proxy) rồi bấm **"Chạy Claude"** / **"Chạy Codex"** — cả hai chạy cùng lúc thoải mái.
- Chi tiết đầy đủ: xem mục "0. Cách nhanh nhất — GUI" trong `README.md`.

Phần dưới đây là cách chạy tay bằng terminal, cho ai không muốn dùng GUI.

## 1. Chỉ dùng browser riêng đi Wi-Fi (CUS)

Mở terminal **Run as Administrator**:

```bash
cd D:\NetworkCoordinator
.venv\Scripts\python.exe coordinator.py --config config.yaml
```

.venv\Scripts\python.exe browser.py --browser chrome

Đóng cửa sổ browser hoặc `Ctrl+C` để dừng và tự dọn.

## 2. Dùng Claude Code / CLI qua mạng CUS

**Bước 1 — mở 1 terminal ADMIN, giữ chạy (không đóng):**

```bash
cd D:\NetworkCoordinator
.venv\Scripts\python.exe coordinator.py --serve
```

**Bước 2 — mở 1 terminal khác (không cần admin), chạy claude:**

```bash
D:\NetworkCoordinator\.venv\Scripts\python.exe D:\NetworkCoordinator\cust.py claude
```

> Dùng đường dẫn đầy đủ như trên thì **không cần `cd` vào `D:\NetworkCoordinator`** trước — thư mục làm việc hiện tại của bạn giữ nguyên.

Test thử đường CUS còn thông không:

```bash
D:\NetworkCoordinator\.venv\Scripts\python.exe D:\NetworkCoordinator\cust.py check
```

## 3. (Tuỳ chọn) Gõ `claude` ở bất kỳ đâu không cần đường dẫn dài

**Cách A — file `.cmd`:** tạo `C:\Users\LGIT\bin\claude.cmd` (thêm `C:\Users\LGIT\bin` vào PATH nếu chưa có):

```bat
@echo off
D:\NetworkCoordinator\.venv\Scripts\python.exe D:\NetworkCoordinator\cust.py claude %*
```

**Cách B — PowerShell profile** (`$PROFILE`):

```powershell
function claude { & "D:\NetworkCoordinator\.venv\Scripts\python.exe" "D:\NetworkCoordinator\cust.py" claude @args }
```

Sau đó chỉ cần gõ:

```bash
claude
```

## Lưu ý

- Terminal `--serve` phải luôn chạy nền (ADMIN) trước khi dùng `cust.py`/`claude`.
- Database, web/API nội bộ: chạy ở shell/terminal **thường**, không cần qua `cust.py`.
- Muốn mở shell riêng đã cắm sẵn proxy (thay vì gọi lệnh `claude` lẻ):
  ```bash
  D:\NetworkCoordinator\.venv\Scripts\python.exe D:\NetworkCoordinator\cust.py shell
  ```
</content>
</invoke>
