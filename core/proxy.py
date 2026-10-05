"""SOCKS5 proxy bind outbound socket vào một source IP cụ thể.

Điểm cốt lõi của cả tool: proxy không tự "đi ra Wi-Fi". Khi mở kết nối ra
ngoài ta truyền ``local_addr=(bind_ip, 0)`` để OS chọn route theo source IP đó.
Nếu ``bind_ip`` là IP của card Wi-Fi thì traffic đi ra qua Wi-Fi, dù default
gateway của máy vẫn là LAN. Không đụng gì tới routing table.

Hỗ trợ SOCKS5 no-auth, command CONNECT, address type:
  - 0x01 IPv4
  - 0x03 domain  (remote DNS — proxy tự resolve)
  - 0x04 IPv6

Lưu ý DNS: kết nối TCP ra remote chắc chắn bind đúng source IP -> đi Wi-Fi.
Nhưng bước resolve domain (0x03) dùng ``loop.getaddrinfo`` qua resolver hệ
thống, query DNS đó có thể đi qua LAN. Với mục tiêu hiện tại coi như đủ; nếu
cần triệt để có thể nâng cấp gửi DNS từ socket đã bind sau này.
"""

import asyncio
import socket
import struct

# SOCKS5 constants
SOCKS_VERSION = 0x05
CMD_CONNECT = 0x01
ATYP_IPV4 = 0x01
ATYP_DOMAIN = 0x03
ATYP_IPV6 = 0x04

# Reply codes (RFC 1928)
REP_SUCCEEDED = 0x00
REP_GENERAL_FAILURE = 0x01
REP_HOST_UNREACHABLE = 0x04
REP_CONN_REFUSED = 0x05
REP_CMD_NOT_SUPPORTED = 0x07
REP_ATYP_NOT_SUPPORTED = 0x08

BUFFER_SIZE = 64 * 1024


async def _relay(reader, writer):
    """Đẩy dữ liệu một chiều từ reader -> writer cho tới EOF."""
    try:
        while True:
            data = await reader.read(BUFFER_SIZE)
            if not data:
                break
            writer.write(data)
            await writer.drain()
    except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
        pass
    finally:
        try:
            writer.close()
        except OSError:
            pass


def _build_reply(rep, atyp=ATYP_IPV4, addr=b"\x00\x00\x00\x00", port=0):
    """Dựng gói reply SOCKS5."""
    return struct.pack("!BBBB", SOCKS_VERSION, rep, 0x00, atyp) + addr + struct.pack("!H", port)


async def open_upstream(host, port, bind_ip):
    """Mo ket noi outbound bind vao source IP Wi-Fi. Dung chung cho SOCKS + HTTP proxy.

    Day la diem cot loi cua ca tool: truyen ``local_addr=(bind_ip, 0)`` de OS chon
    route theo source IP -> traffic di ra Wi-Fi (CUS) du default gateway van la LAN.

    - ``bind_ip`` co the la chuoi co dinh HOAC callable tra ve IP hien tai (de
      coordinator cap nhat khi Wi-Fi roi/doi IP ma khong phai restart proxy).
    - Raise ``RuntimeError`` neu chua co IP (Wi-Fi dang mat ket noi) -> caller tu
      quyet cach bao loi cho protocol cua minh.
    - De ``OSError``/``socket.gaierror`` propagate khi connect/resolve that bai.

    Family duoc ghim theo bind_ip (IPv4 cho Wi-Fi 172.16.x) nen open_connection chi
    xet A record -> dung y do IPv4-over-Wi-Fi.
    """
    current_bind = bind_ip() if callable(bind_ip) else bind_ip
    if not current_bind:
        raise RuntimeError("bind_ip unavailable")
    family = socket.AF_INET6 if ":" in current_bind else socket.AF_INET
    return await asyncio.open_connection(
        host=host, port=port, local_addr=(current_bind, 0), family=family
    )


async def _handle_client(reader, writer, bind_ip):
    peer = writer.get_extra_info("peername")
    try:
        await _negotiate_and_relay(reader, writer, bind_ip)
    except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, asyncio.IncompleteReadError):
        pass
    except Exception as exc:  # noqa: BLE001 - log rồi đóng, không để 1 client làm sập server
        print(f"[proxy] error handling client {peer}: {exc!r}")
    finally:
        try:
            writer.close()
        except OSError:
            pass


async def _negotiate_and_relay(reader, writer, bind_ip):
    # --- Greeting: VER, NMETHODS, METHODS[NMETHODS] ---
    header = await reader.readexactly(2)
    if header[0] != SOCKS_VERSION:
        return  # không phải SOCKS5, bỏ qua
    nmethods = header[1]
    await reader.readexactly(nmethods)  # đọc bỏ danh sách method, ta chỉ chấp no-auth
    # Trả lời: chọn method 0x00 (no auth)
    writer.write(struct.pack("!BB", SOCKS_VERSION, 0x00))
    await writer.drain()

    # --- Request: VER, CMD, RSV, ATYP, DST.ADDR, DST.PORT ---
    req = await reader.readexactly(4)
    ver, cmd, _rsv, atyp = req
    if ver != SOCKS_VERSION:
        return
    if cmd != CMD_CONNECT:
        writer.write(_build_reply(REP_CMD_NOT_SUPPORTED))
        await writer.drain()
        return

    if atyp == ATYP_IPV4:
        host = socket.inet_ntoa(await reader.readexactly(4))
    elif atyp == ATYP_IPV6:
        host = socket.inet_ntop(socket.AF_INET6, await reader.readexactly(16))
    elif atyp == ATYP_DOMAIN:
        length = (await reader.readexactly(1))[0]
        host = (await reader.readexactly(length)).decode("idna")
    else:
        writer.write(_build_reply(REP_ATYP_NOT_SUPPORTED))
        await writer.drain()
        return

    port = struct.unpack("!H", await reader.readexactly(2))[0]

    # --- Mở kết nối ra remote, bind vào source IP (đây là cả mục đích của tool) ---
    # Dùng chung open_upstream với HTTP proxy (proxy.open_upstream) thay vì tự lặp
    # lại logic bind ở đây.
    try:
        remote_reader, remote_writer = await open_upstream(host, port, bind_ip)
    except RuntimeError:
        # Wi-Fi dang mat ket noi -> bao host unreachable, browser se thu lai.
        writer.write(_build_reply(REP_HOST_UNREACHABLE))
        await writer.drain()
        return
    except (socket.gaierror, OSError) as exc:
        rep = REP_CONN_REFUSED if isinstance(exc, ConnectionRefusedError) else REP_HOST_UNREACHABLE
        writer.write(_build_reply(rep))
        await writer.drain()
        return

    # --- Reply thành công, kèm địa chỉ local mà ta đã bind ---
    bound_host, bound_port = remote_writer.get_extra_info("sockname")[:2]
    family = socket.AF_INET6 if ":" in bound_host else socket.AF_INET
    try:
        if family == socket.AF_INET6:
            bnd_addr = socket.inet_pton(socket.AF_INET6, bound_host)
            writer.write(_build_reply(REP_SUCCEEDED, ATYP_IPV6, bnd_addr, bound_port))
        else:
            bnd_addr = socket.inet_aton(bound_host)
            writer.write(_build_reply(REP_SUCCEEDED, ATYP_IPV4, bnd_addr, bound_port))
        await writer.drain()
    except OSError:
        remote_writer.close()
        return

    # --- Relay 2 chiều cho tới khi một phía EOF ---
    await asyncio.gather(
        _relay(reader, remote_writer),
        _relay(remote_reader, writer),
    )


def _quiet_benign_errors(loop, context):
    """Nuot cac loi reset/abort vo hai tu Proactor transport tren Windows.

    Khi server o xa dong ket noi dot ngot (RST -> WinError 10054), asyncio goi
    socket.shutdown() tren socket da chet va nem ConnectionResetError tu callback
    _call_connection_lost (ngoai tam bat cua _relay). Day la chuyen binh thuong
    khi duyet web; chi suppress dung loai nay, con lai van bao mac dinh.
    """
    exc = context.get("exception")
    if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
        return
    loop.default_exception_handler(context)


async def run_proxy(listen_host, listen_port, bind_ip):
    """Khởi động SOCKS5 server, trả về asyncio.Server đang chạy.

    Mọi kết nối outbound sẽ bind vào ``bind_ip`` (source IP card Wi-Fi).
    ``bind_ip`` có thể là chuỗi cố định HOẶC callable trả về IP hiện tại — dùng
    callable để cập nhật IP khi Wi-Fi rớt/đổi IP mà không phải restart server.
    Caller chịu trách nhiệm ``serve_forever()`` hoặc đóng server khi xong.
    """
    asyncio.get_running_loop().set_exception_handler(_quiet_benign_errors)
    server = await asyncio.start_server(
        lambda r, w: _handle_client(r, w, bind_ip),
        host=listen_host,
        port=listen_port,
    )
    return server


async def _main():
    import argparse

    parser = argparse.ArgumentParser(description="SOCKS5 proxy bind outbound vao source IP cho truoc.")
    parser.add_argument("--listen-host", default="127.0.0.1")
    parser.add_argument("--listen-port", type=int, default=1080)
    parser.add_argument("--bind-ip", required=True, help="Source IP de bind outbound (vd: IP card Wi-Fi).")
    args = parser.parse_args()

    server = await run_proxy(args.listen_host, args.listen_port, args.bind_ip)
    addrs = ", ".join(str(s.getsockname()) for s in server.sockets)
    print(f"[proxy] listening on {addrs}, bind outbound -> {args.bind_ip}")
    print("[proxy] Ctrl+C to stop.")
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(_main())
    except KeyboardInterrupt:
        print("\n[proxy] stopped.")
