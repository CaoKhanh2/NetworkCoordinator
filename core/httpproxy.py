"""HTTP forward proxy (CONNECT + absolute-form) that binds outbound to the Wi-Fi source IP.

Alongside the SOCKS5 proxy (core/proxy.py), this module serves CLI tools that
ONLY read HTTP_PROXY/HTTPS_PROXY and do NOT support SOCKS (e.g. Claude Code), or
are unreliable with SOCKS5 on Windows (e.g. Codex). It reuses the exact same
bind as SOCKS: every outbound connection goes through ``proxy.open_upstream``
-> binds the Wi-Fi source IP -> leaves via CUS, even though the machine's
default gateway is still LAN.

Supports:
  - ``CONNECT host:port``  -> tunnel (HTTPS, nearly 100% of Claude/Codex traffic).
  - ``GET http://host/..`` (absolute-form) -> forward plain HTTP.

Listens on 127.0.0.1 (localhost-only). All runtime messages stay ASCII-only to
avoid crashing the cp1252 console on Windows.

Standalone: .venv\\Scripts\\python.exe -m core.httpproxy --bind-ip <Wi-Fi IP>
"""

import asyncio
import socket
import urllib.parse

# Reuse the SOCKS proxy's relay, benign-error suppression and bind helper.
from .proxy import _quiet_benign_errors, _relay, open_upstream  # noqa: F401

CONNECT_OK = b"HTTP/1.1 200 Connection Established\r\n\r\n"

# Hop-by-hop / proxy headers: not forwarded upstream (origin-form request).
_STRIP_HEADERS = ("proxy-connection", "connection", "proxy-authorization", "keep-alive", "te", "trailer", "upgrade")


def _resp(status_line):
    """Build a minimal (ASCII) HTTP response to report an error to the client."""
    body = "HTTP/1.1 %s\r\nConnection: close\r\nContent-Length: 0\r\n\r\n" % status_line
    return body.encode("ascii")


def _split_hostport(target, default_port):
    """Split 'host:port' -> (host, port). Supports IPv6 literals '[::1]:443'.

    Returns (None, None) if no host can be parsed.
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


async def _tunnel_connect(creader, cwriter, host, port, bind_ip, active_writers=None):
    """CONNECT: open a tunnel to host:port (bound to Wi-Fi), then relay raw bytes both ways.

    The TLS ClientHello has not been read yet (we stop at \\r\\n\\r\\n), so it is
    still in the client buffer -> ``_relay(creader, rwriter)`` pushes it upstream.
    """
    try:
        rreader, rwriter = await open_upstream(host, port, bind_ip)
    except RuntimeError:  # Wi-Fi is disconnected -> no bind IP yet
        cwriter.write(_resp("503 Service Unavailable"))
        await cwriter.drain()
        return
    except (OSError, socket.gaierror):
        cwriter.write(_resp("502 Bad Gateway"))
        await cwriter.drain()
        return

    if active_writers is not None:
        active_writers.add(rwriter)
    try:
        cwriter.write(CONNECT_OK)
        await cwriter.drain()
        await asyncio.gather(_relay(creader, rwriter), _relay(rreader, cwriter))
    finally:
        if active_writers is not None:
            active_writers.discard(rwriter)
        try:
            rwriter.close()
        except (OSError, RuntimeError):
            pass


async def _forward_absolute(creader, cwriter, method, url, version, header_lines, bind_ip, active_writers=None):
    """Plain HTTP absolute-form: 'GET http://host/path' -> forward as origin-form.

    Drops hop-by-hop headers and forces 'Connection: close' (avoids the
    keep-alive/multiplexing bug where a simple proxy relays a second request
    into the old upstream connection).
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

    if active_writers is not None:
        active_writers.add(rwriter)
    try:
        out = ["%s %s %s" % (method, path, version)]
        for line in header_lines:
            name = line.split(":", 1)[0].strip().lower()
            if name in _STRIP_HEADERS:
                continue
            out.append(line)
        out.append("Connection: close")
        rwriter.write(("\r\n".join(out) + "\r\n\r\n").encode("latin-1"))
        await rwriter.drain()
        # A POST body (if any) is still in creader -> relay pushes it on. The response comes back from upstream.
        await asyncio.gather(_relay(creader, rwriter), _relay(rreader, cwriter))
    finally:
        if active_writers is not None:
            active_writers.discard(rwriter)
        try:
            rwriter.close()
        except (OSError, RuntimeError):
            pass


async def _handle_client(reader, writer, bind_ip, active_writers=None):
    if active_writers is not None:
        active_writers.add(writer)
    peer = writer.get_extra_info("peername")
    try:
        try:
            head = await reader.readuntil(b"\r\n\r\n")
        except asyncio.IncompleteReadError:
            return  # client closed before sending the full header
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
            await _tunnel_connect(reader, writer, host, port, bind_ip, active_writers)
        elif "://" in target:
            await _forward_absolute(reader, writer, method, target, version, header_lines, bind_ip, active_writers)
        else:
            # origin-form without a scheme -> the client is not using us as a proxy.
            writer.write(_resp("501 Not Implemented"))
            await writer.drain()
    except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, asyncio.IncompleteReadError):
        pass
    except Exception as exc:  # noqa: BLE001 - log and close; one client must not crash the server
        print("[httpproxy] error handling client %r: %r" % (peer, exc))
    finally:
        if active_writers is not None:
            active_writers.discard(writer)
        try:
            writer.close()
        except (OSError, RuntimeError):
            pass


async def run_http_proxy(listen_host, listen_port, bind_ip):
    """Start the HTTP proxy server and return the running asyncio.Server.

    Every outbound connection binds to ``bind_ip`` (the Wi-Fi adapter's source
    IP). ``bind_ip`` may be a fixed string OR a callable returning the current
    IP. The caller must close the server when done. Shares the exception
    handler with SOCKS (idempotent).
    """
    asyncio.get_running_loop().set_exception_handler(_quiet_benign_errors)
    active_writers = set()
    server = await asyncio.start_server(
        lambda r, w: _handle_client(r, w, bind_ip, active_writers),
        host=listen_host,
        port=listen_port,
        limit=1 << 20,  # large header blocks (cookies...) must not overrun the readuntil limit
    )
    server.active_writers = active_writers
    return server


async def _main():
    import argparse

    parser = argparse.ArgumentParser(description="HTTP proxy (CONNECT + absolute-form) that binds outbound to a source IP.")
    parser.add_argument("--listen-host", default="127.0.0.1")
    parser.add_argument("--listen-port", type=int, default=1081)
    parser.add_argument("--bind-ip", required=True, help="Source IP to bind outbound to (e.g. the Wi-Fi adapter IP).")
    args = parser.parse_args()

    server = await run_http_proxy(args.listen_host, args.listen_port, args.bind_ip)
    addrs = ", ".join(str(s.getsockname()) for s in server.sockets)
    print("[httpproxy] listening on %s, bind outbound -> %s" % (addrs, args.bind_ip))
    print("[httpproxy] Ctrl+C to stop.")
    try:
        async with server:
            await server.serve_forever()
    finally:
        for w in list(getattr(server, "active_writers", [])):
            try:
                w.close()
            except (OSError, RuntimeError):
                pass


if __name__ == "__main__":
    try:
        asyncio.run(_main())
    except KeyboardInterrupt:
        print("\n[httpproxy] stopped.")
