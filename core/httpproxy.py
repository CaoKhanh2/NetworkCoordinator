"""HTTP forward proxy (CONNECT + absolute-form) bind outbound vào source IP Wi-Fi.

Song song voi SOCKS5 proxy.py, module nay phuc vu cac CLI tool CHI doc bien moi
truong HTTP_PROXY/HTTPS_PROXY chu KHONG ho tro SOCKS (vd Claude Code) hoac khong
on dinh voi SOCKS5 tren Windows (vd Codex). No tai dung y het lang bind cua SOCKS:
moi ket noi ra ngoai deu qua ``proxy.open_upstream`` -> bind source IP Wi-Fi ->
di ra CUS, du default gateway may van la LAN.

Ho tro:
  - ``CONNECT host:port``  -> tunnel (HTTPS, gan nhu 100% traffic cua Claude/Codex).
  - ``GET http://host/..`` (absolute-form) -> forward plain HTTP.

Lang nghe 127.0.0.1 (localhost-only). Moi thong bao runtime giu ASCII-only de
tranh crash console cp1252 tren Windows.
"""

import asyncio
import socket
import urllib.parse

# Tai dung lang relay + suppress loi vo hai + helper bind cua SOCKS proxy.
from .proxy import _quiet_benign_errors, _relay, open_upstream  # noqa: F401

CONNECT_OK = b"HTTP/1.1 200 Connection Established\r\n\r\n"

# Header hop-by-hop / cua proxy: khong forward len upstream (dung origin-form).
_STRIP_HEADERS = ("proxy-connection", "connection", "proxy-authorization", "keep-alive", "te", "trailer", "upgrade")


def _resp(status_line):
    """Dung 1 response HTTP toi gian (ASCII) de bao loi cho client."""
    body = "HTTP/1.1 %s\r\nConnection: close\r\nContent-Length: 0\r\n\r\n" % status_line
    return body.encode("ascii")


def _split_hostport(target, default_port):
    """Tach 'host:port' -> (host, port). Ho tro IPv6 literal '[::1]:443'.

    Tra ve (None, None) neu khong parse duoc host.
    """
    if not target:
        return None, None
    if target.startswith("["):  # IPv6 literal: [addr]:port
        idx = target.find("]")
        if idx == -1:
            return None, None
        host = target[1:idx]
        rest = target[idx + 1:]
        if rest.startswith(":") and rest[1:].isdigit():
            return host, int(rest[1:])
        return host, default_port
    if ":" in target:
        h, p = target.rsplit(":", 1)
        return (h or None), (int(p) if p.isdigit() else default_port)
    return target, default_port


async def _tunnel_connect(creader, cwriter, host, port, bind_ip):
    """CONNECT: mo tunnel toi host:port (bind Wi-Fi) roi relay raw 2 chieu.

    ClientHello TLS chua duoc doc (ta dung o \\r\\n\\r\\n) nen van nam trong buffer
    client -> ``_relay(creader, rwriter)`` day len upstream.
    """
    try:
        rreader, rwriter = await open_upstream(host, port, bind_ip)
    except RuntimeError:  # Wi-Fi dang mat ket noi -> chua co bind IP
        cwriter.write(_resp("503 Service Unavailable"))
        await cwriter.drain()
        return
    except (OSError, socket.gaierror):
        cwriter.write(_resp("502 Bad Gateway"))
        await cwriter.drain()
        return
    cwriter.write(CONNECT_OK)
    await cwriter.drain()
    await asyncio.gather(_relay(creader, rwriter), _relay(rreader, cwriter))


async def _forward_absolute(creader, cwriter, method, url, version, header_lines, bind_ip):
    """Plain HTTP absolute-form: 'GET http://host/path' -> forward origin-form.

    Bo header hop-by-hop, ep 'Connection: close' (tranh bug keep-alive/multiplex khi
    proxy don gian bi relay nham request thu 2 vao upstream cu).
    """
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname
    if not host:
        cwriter.write(_resp("400 Bad Request"))
        await cwriter.drain()
        return
    port = parts.port or 80
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query

    try:
        rreader, rwriter = await open_upstream(host, port, bind_ip)
    except RuntimeError:
        cwriter.write(_resp("503 Service Unavailable"))
        await cwriter.drain()
        return
    except (OSError, socket.gaierror):
        cwriter.write(_resp("502 Bad Gateway"))
        await cwriter.drain()
        return

    out = ["%s %s %s" % (method, path, version)]
    for line in header_lines:
        name = line.split(":", 1)[0].strip().lower()
        if name in _STRIP_HEADERS:
            continue
        out.append(line)
    out.append("Connection: close")
    rwriter.write(("\r\n".join(out) + "\r\n\r\n").encode("latin-1"))
    await rwriter.drain()
    # Body POST (neu co) van nam trong creader -> relay day tiep. Response ve tu upstream.
    await asyncio.gather(_relay(creader, rwriter), _relay(rreader, cwriter))


async def _handle_client(reader, writer, bind_ip):
    peer = writer.get_extra_info("peername")
    try:
        try:
            head = await reader.readuntil(b"\r\n\r\n")
        except asyncio.IncompleteReadError:
            return  # client dong truoc khi gui xong header
        except asyncio.LimitOverrunError:
            writer.write(_resp("431 Request Header Fields Too Large"))
            await writer.drain()
            return

        lines = head.split(b"\r\n")
        request_line = lines[0].decode("latin-1")
        header_lines = [ln.decode("latin-1") for ln in lines[1:] if ln]
        bits = request_line.split(" ")
        if len(bits) < 3:
            writer.write(_resp("400 Bad Request"))
            await writer.drain()
            return
        method, target, version = bits[0], bits[1], bits[2]

        if method.upper() == "CONNECT":
            host, port = _split_hostport(target, default_port=443)
            if not host:
                writer.write(_resp("400 Bad Request"))
                await writer.drain()
                return
            await _tunnel_connect(reader, writer, host, port, bind_ip)
        elif "://" in target:
            await _forward_absolute(reader, writer, method, target, version, header_lines, bind_ip)
        else:
            # origin-form khong co scheme -> client khong dung ta lam proxy.
            writer.write(_resp("501 Not Implemented"))
            await writer.drain()
    except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, asyncio.IncompleteReadError):
        pass
    except Exception as exc:  # noqa: BLE001 - log roi dong, khong de 1 client lam sap server
        print("[httpproxy] error handling client %r: %r" % (peer, exc))
    finally:
        try:
            writer.close()
        except OSError:
            pass


async def run_http_proxy(listen_host, listen_port, bind_ip):
    """Khoi dong HTTP proxy server, tra ve asyncio.Server dang chay.

    Moi ket noi outbound bind vao ``bind_ip`` (source IP card Wi-Fi). ``bind_ip`` co
    the la chuoi co dinh HOAC callable tra ve IP hien tai. Caller chiu trach nhiem
    dong server khi xong. Dung chung exception handler voi SOCKS (idempotent).
    """
    asyncio.get_running_loop().set_exception_handler(_quiet_benign_errors)
    server = await asyncio.start_server(
        lambda r, w: _handle_client(r, w, bind_ip),
        host=listen_host,
        port=listen_port,
        limit=1 << 20,  # header block lon (cookie...) khong lam readuntil vo limit
    )
    return server


async def _main():
    import argparse

    parser = argparse.ArgumentParser(description="HTTP proxy (CONNECT + absolute-form) bind outbound vao source IP.")
    parser.add_argument("--listen-host", default="127.0.0.1")
    parser.add_argument("--listen-port", type=int, default=1081)
    parser.add_argument("--bind-ip", required=True, help="Source IP de bind outbound (vd: IP card Wi-Fi).")
    args = parser.parse_args()

    server = await run_http_proxy(args.listen_host, args.listen_port, args.bind_ip)
    addrs = ", ".join(str(s.getsockname()) for s in server.sockets)
    print("[httpproxy] listening on %s, bind outbound -> %s" % (addrs, args.bind_ip))
    print("[httpproxy] Ctrl+C to stop.")
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(_main())
    except KeyboardInterrupt:
        print("\n[httpproxy] stopped.")
