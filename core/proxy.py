"""SOCKS5 proxy that binds its outbound socket to a specific source IP.

The core idea of the whole tool: the proxy does not "go out via Wi-Fi" by
itself. When opening an outbound connection we pass ``local_addr=(bind_ip, 0)``
so the OS picks the route by that source IP. If ``bind_ip`` is the Wi-Fi
adapter's IP, traffic leaves via Wi-Fi even though the machine's default
gateway is still LAN. The routing table is never touched.

Supports SOCKS5 no-auth, the CONNECT command, and address types:
  - 0x01 IPv4
  - 0x03 domain  (remote DNS - the proxy resolves it)
  - 0x04 IPv6

DNS note: the outbound TCP connection is always bound to the right source IP
-> goes via Wi-Fi. But resolving a domain (0x03) uses ``loop.getaddrinfo``
through the system resolver, so that DNS query may go via LAN. Good enough for
now; a full fix would send DNS from the bound socket later.

Standalone: .venv\\Scripts\\python.exe -m core.proxy --bind-ip <Wi-Fi IP>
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
    """Copy data one way from reader -> writer until EOF."""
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
        except (OSError, RuntimeError):
            pass


def _build_reply(rep, atyp=ATYP_IPV4, addr=b"\x00\x00\x00\x00", port=0):
    """Build a SOCKS5 reply packet."""
    return struct.pack("!BBBB", SOCKS_VERSION, rep, 0x00, atyp) + addr + struct.pack("!H", port)


async def open_upstream(host, port, bind_ip):
    """Open an outbound connection bound to the Wi-Fi source IP. Shared by the SOCKS and HTTP proxies.

    This is the core of the whole tool: passing ``local_addr=(bind_ip, 0)`` makes
    the OS pick the route by source IP -> traffic leaves via Wi-Fi (CUS) even
    though the default gateway is still LAN.

    - ``bind_ip`` may be a fixed string OR a callable returning the current IP (so
      the coordinator can update it when Wi-Fi drops/changes IP without
      restarting the proxy).
    - Raises ``RuntimeError`` if there is no IP yet (Wi-Fi is disconnected) ->
      the caller decides how to report it in its own protocol.
    - Lets ``OSError``/``socket.gaierror`` propagate when connect/resolve fails.

    The family is pinned by bind_ip (IPv4 for Wi-Fi 172.16.x), so open_connection
    only considers A records -> IPv4-over-Wi-Fi, as intended.
    """
    current_bind = bind_ip() if callable(bind_ip) else bind_ip
    if not current_bind:
        raise RuntimeError("bind_ip unavailable")
    family = socket.AF_INET6 if ":" in current_bind else socket.AF_INET
    return await asyncio.open_connection(
        host=host, port=port, local_addr=(current_bind, 0), family=family
    )


async def _handle_client(reader, writer, bind_ip, active_writers=None):
    if active_writers is not None:
        active_writers.add(writer)
    peer = writer.get_extra_info("peername")
    try:
        await _negotiate_and_relay(reader, writer, bind_ip, active_writers)
    except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, asyncio.IncompleteReadError):
        pass
    except Exception as exc:  # noqa: BLE001 - log and close; one client must not crash the server
        print(f"[proxy] error handling client {peer}: {exc!r}")
    finally:
        if active_writers is not None:
            active_writers.discard(writer)
        try:
            writer.close()
        except (OSError, RuntimeError):
            pass


async def _negotiate_and_relay(reader, writer, bind_ip, active_writers=None):
    # --- Greeting: VER, NMETHODS, METHODS[NMETHODS] ---
    header = await reader.readexactly(2)
    if header[0] != SOCKS_VERSION:
        return  # not SOCKS5, ignore
    nmethods = header[1]
    await reader.readexactly(nmethods)  # read and discard the method list; we only accept no-auth
    # Reply: choose method 0x00 (no auth)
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

    # --- Open the remote connection bound to the source IP (the whole point of the tool) ---
    # Shares open_upstream with the HTTP proxy instead of repeating the bind logic here.
    try:
        remote_reader, remote_writer = await open_upstream(host, port, bind_ip)
    except RuntimeError:
        # Wi-Fi is disconnected -> report host unreachable; the browser will retry.
        writer.write(_build_reply(REP_HOST_UNREACHABLE))
        await writer.drain()
        return
    except (socket.gaierror, OSError) as exc:
        rep = REP_CONN_REFUSED if isinstance(exc, ConnectionRefusedError) else REP_HOST_UNREACHABLE
        writer.write(_build_reply(rep))
        await writer.drain()
        return

    if active_writers is not None:
        active_writers.add(remote_writer)
    try:
        # --- Success reply, with the local address we bound to ---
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
            try:
                remote_writer.close()
            except (OSError, RuntimeError):
                pass
            return

        # --- Relay both ways until one side hits EOF ---
        await asyncio.gather(
            _relay(reader, remote_writer),
            _relay(remote_reader, writer),
        )
    finally:
        if active_writers is not None:
            active_writers.discard(remote_writer)
        try:
            remote_writer.close()
        except (OSError, RuntimeError):
            pass


def _quiet_benign_errors(loop, context):
    """Swallow harmless reset/abort errors from the Proactor transport on Windows.

    When a remote server closes abruptly (RST -> WinError 10054), asyncio calls
    socket.shutdown() on the dead socket and raises ConnectionResetError from the
    _call_connection_lost callback (outside _relay's reach). This is normal while
    browsing; only these errors are suppressed, everything else is reported as usual.
    """
    exc = context.get("exception")
    if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
        return
    if isinstance(exc, RuntimeError) and "Event loop is closed" in str(exc):
        return
    loop.default_exception_handler(context)


async def run_proxy(listen_host, listen_port, bind_ip):
    """Start the SOCKS5 server and return the running asyncio.Server.

    Every outbound connection binds to ``bind_ip`` (the Wi-Fi adapter's source IP).
    ``bind_ip`` may be a fixed string OR a callable returning the current IP - use
    a callable to update the IP when Wi-Fi drops/changes IP without restarting
    the server. The caller must ``serve_forever()`` or close the server when done.
    """
    asyncio.get_running_loop().set_exception_handler(_quiet_benign_errors)
    active_writers = set()
    server = await asyncio.start_server(
        lambda r, w: _handle_client(r, w, bind_ip, active_writers),
        host=listen_host,
        port=listen_port,
    )
    server.active_writers = active_writers
    return server


async def _main():
    import argparse

    parser = argparse.ArgumentParser(description="SOCKS5 proxy that binds outbound to a given source IP.")
    parser.add_argument("--listen-host", default="127.0.0.1")
    parser.add_argument("--listen-port", type=int, default=1080)
    parser.add_argument("--bind-ip", required=True, help="Source IP to bind outbound to (e.g. the Wi-Fi adapter IP).")
    args = parser.parse_args()

    server = await run_proxy(args.listen_host, args.listen_port, args.bind_ip)
    addrs = ", ".join(str(s.getsockname()) for s in server.sockets)
    print(f"[proxy] listening on {addrs}, bind outbound -> {args.bind_ip}")
    print("[proxy] Ctrl+C to stop.")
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
        print("\n[proxy] stopped.")
