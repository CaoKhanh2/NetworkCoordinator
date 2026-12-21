"""Detect network adapters and IPv4 addresses, plus a helper to connect Wi-Fi by SSID.

Detection (spec 5.2): based on psutil.net_if_addrs() + net_if_stats().
  - Skips APIPA (169.254.*) and loopback addresses.
  - find_wifi_ip(hint="Wi-Fi"): IPv4 of the interface whose name contains hint.
  - find_lan_ip(): same for the Ethernet adapter (display/verification only).
  - detect_cus(): which interface carries CUS right now (Wi-Fi, or a wired
    adapter), and find_corp_lan(): the corporate LAN, if any.

Wi-Fi connect (beyond the original plan, per the "auto-connect, password
optional" decision): if the machine already has a profile for / is connected
to the SSID, use it as is; only when there is no profile is the password used
to create a WPA2PSK profile and connect. Everything goes through netsh wlan ->
the routing table and default gateway are NOT touched.

All runtime messages stay ASCII-only to avoid crashing the cp1252 console on Windows.

Standalone: .venv\\Scripts\\python.exe -m core.netdetect
"""

import ipaddress
import socket
import subprocess
import sys
import time

try:
    import psutil
except ImportError:  # pragma: no cover - clear message if the dependency is missing
    print("[netdetect] psutil is missing. Run: uv add psutil --native-tls", file=sys.stderr)
    raise

# Common interface names for wired adapters (used to guess the LAN).
_LAN_HINTS = ("Ethernet", "Local Area Connection", "eth")

# Virtual / non-physical adapters -> excluded when guessing the LAN (avoids
# picking Hyper-V/WSL vEthernet, VPN, VirtualBox... by mistake).
_VIRTUAL_HINTS = (
    "vethernet", "virtual", "hyper-v", "wsl", "vmware", "vbox", "virtualbox",
    "loopback", "default switch", "bluetooth", "tap-", "tun", "vpn",
)


def _is_virtual(name):
    low = name.lower()
    return any(h in low for h in _VIRTUAL_HINTS)


def _is_usable_ipv4(ip):
    """Reject loopback and APIPA (169.254.*)."""
    if not ip:
        return False
    if ip.startswith("127.") or ip.startswith("169.254."):
        return False
    return True


def list_adapters():
    """Return list[{name, ipv4, is_up}] for every interface.

    Interfaces without a usable IPv4 get ipv4=None but are still listed (for debugging).
    """
    addrs = psutil.net_if_addrs()
    stats = psutil.net_if_stats()
    result = []
    for name, addr_list in addrs.items():
        ipv4 = None
        for a in addr_list:
            if a.family == socket.AF_INET and _is_usable_ipv4(a.address):
                ipv4 = a.address
                break
        is_up = stats[name].isup if name in stats else False
        result.append({"name": name, "ipv4": ipv4, "is_up": is_up})
    return result


def _find_ip_by_hints(hints, prefer_up=True, skip_virtual=False):
    """Find the IPv4 of the first interface whose name contains one of the hints (case-insensitive).

    skip_virtual=True -> skip virtual adapters (vEthernet/WSL/VPN...) to find the real LAN.
    """
    hints_low = [h.lower() for h in hints]
    candidates = list_adapters()
    # Prefer interfaces that are up and have an IPv4.
    ordered = sorted(candidates, key=lambda a: (not a["is_up"],))
    for ad in ordered:
        if skip_virtual and _is_virtual(ad["name"]):
            continue
        name_low = ad["name"].lower()
        if any(h in name_low for h in hints_low):
            if ad["ipv4"] and (ad["is_up"] or not prefer_up):
                return ad["ipv4"]
    return None


def find_wifi_ip(hint="Wi-Fi"):
    """IPv4 of the Wi-Fi adapter (interface whose name contains `hint`). None if not found."""
    return _find_ip_by_hints([hint])


def find_lan_ip(hint=None):
    """IPv4 of the Ethernet/LAN adapter. `hint` overrides the interface name if needed."""
    hints = [hint] if hint else list(_LAN_HINTS)
    return _find_ip_by_hints(hints, skip_virtual=True)


# ---------------------------------------------------------------------------
# CUS transport: Wi-Fi or a wired adapter
# ---------------------------------------------------------------------------

_WIRELESS_NAME_HINTS = ("wi-fi", "wifi", "wireless", "wlan")
_wlan_names = None  # names listed by `netsh wlan show interfaces`, cached once it succeeds


def ip_of(name):
    """IPv4 of the interface with exactly this name, if it is up. None otherwise.
    (Exact match on purpose: "Ethernet" must not match "Ethernet 2".)"""
    for ad in list_adapters():
        if ad["name"].lower() == name.lower() and ad["is_up"] and ad["ipv4"]:
            return ad["ipv4"]
    return None


def is_wireless(name):
    """True if `name` is a Wi-Fi adapter: netsh wlan lists it, or its name says so
    (fallback for when the WLAN service is stopped and netsh lists nothing)."""
    global _wlan_names
    if any(h in name.lower() for h in _WIRELESS_NAME_HINTS):
        return True
    if _wlan_names is None:
        rc, out = _run(["netsh", "wlan", "show", "interfaces"])
        if rc != 0:
            return False  # not cached: the service may come back
        _wlan_names = {
            line.split(":", 1)[1].strip().lower()
            for line in out.splitlines()
            if line.strip().lower().startswith("name") and ":" in line
        }
    return name.lower() in _wlan_names


def in_subnet(ip, subnet):
    try:
        return ipaddress.ip_address(ip) in ipaddress.ip_network(subnet, strict=False)
    except ValueError:
        return False


def find_wired_cus(cus_subnet, exclude=None):
    """(name, ip) of an up, physical, wired adapter whose IPv4 is in the CUS subnet."""
    for ad in list_adapters():
        name = ad["name"]
        if not (ad["is_up"] and ad["ipv4"]) or _is_virtual(name):
            continue
        if exclude and name.lower() == exclude.lower():
            continue
        if in_subnet(ad["ipv4"], cus_subnet) and not is_wireless(name):
            return name, ad["ipv4"]
    return None


def find_corp_lan(cus_iface, cus_subnet, hint="Ethernet"):
    """(name, ip) of the corporate LAN: an up, physical, wired adapter that is not
    the CUS interface and whose IP is outside the CUS subnet. Tries `hint`
    (routing.lan_interface) by exact name first. None means single-NIC CUS mode."""
    adapters = [
        ad for ad in list_adapters()
        if ad["is_up"] and ad["ipv4"] and not _is_virtual(ad["name"])
        and ad["name"].lower() != (cus_iface or "").lower()
        and not in_subnet(ad["ipv4"], cus_subnet)
        and not is_wireless(ad["name"])
    ]
    adapters.sort(key=lambda ad: ad["name"].lower() != (hint or "").lower())
    return (adapters[0]["name"], adapters[0]["ipv4"]) if adapters else None


def detect_cus(iface, ssid, cus_subnet):
    """Where CUS is right now, WITHOUT connecting anything.

    Returns {"kind": "wifi" | "lan", "iface", "ip", "ssid"}; "ip" is None when
    CUS is not usable yet. Order:
      1. `iface` (wifi.interface) is a wired adapter -> that adapter.
      2. Wi-Fi is connected to `ssid` with an IP -> Wi-Fi.
      3. Another wired adapter has an IP in `cus_subnet` -> that adapter
         (CUS cable plugged in while Wi-Fi is down).
      4. Otherwise Wi-Fi with ip=None; the caller may connect it.
    """
    if not is_wireless(iface):
        return {"kind": "lan", "iface": iface, "ip": ip_of(iface), "ssid": None}
    cur = get_current_ssid(iface)
    ip = find_wifi_ip(iface) if cur == ssid else None
    if ip:
        return {"kind": "wifi", "iface": iface, "ip": ip, "ssid": cur}
    wired = find_wired_cus(cus_subnet, exclude=iface)
    if wired:
        return {"kind": "lan", "iface": wired[0], "ip": wired[1], "ssid": None}
    return {"kind": "wifi", "iface": iface, "ip": None, "ssid": cur}


# ---------------------------------------------------------------------------
# Wi-Fi connect via netsh (Windows)
# ---------------------------------------------------------------------------

# Minimal WPA2-PSK profile. {ssid} and {password} are filled in.
_PROFILE_XML = """<?xml version="1.0"?>
<WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1">
  <name>{ssid}</name>
  <SSIDConfig>
    <SSID>
      <name>{ssid}</name>
    </SSID>
  </SSIDConfig>
  <connectionType>ESS</connectionType>
  <connectionMode>auto</connectionMode>
  <MSM>
    <security>
      <authEncryption>
        <authentication>WPA2PSK</authentication>
        <encryption>AES</encryption>
        <useOneX>false</useOneX>
      </authEncryption>
      <sharedKey>
        <keyType>passPhrase</keyType>
        <protected>false</protected>
        <keyMaterial>{password}</keyMaterial>
      </sharedKey>
    </security>
  </MSM>
</WLANProfile>
"""


def _run(cmd):
    """Run netsh and return (returncode, stdout+stderr). Never raises."""
    proc = subprocess.run(
        cmd, capture_output=True, text=True, errors="ignore"
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def get_current_ssid(interface="Wi-Fi"):
    """SSID currently connected on `interface`, or None if not connected."""
    _, out = _run(["netsh", "wlan", "show", "interfaces"])
    cur_name = None
    cur_ssid = None
    for line in out.splitlines():
        s = line.strip()
        low = s.lower()
        if low.startswith("name") and ":" in s:
            cur_name = s.split(":", 1)[1].strip()
        elif low.startswith("ssid") and not low.startswith("bssid") and ":" in s:
            ssid = s.split(":", 1)[1].strip()
            if cur_name and cur_name.lower() == interface.lower():
                cur_ssid = ssid
    return cur_ssid or None


def radio_software_on(interface="Wi-Fi"):
    """True if the Wi-Fi radio is on (Software On). None if it cannot be determined."""
    _, out = _run(["netsh", "wlan", "show", "interfaces"])
    for line in out.splitlines():
        low = line.strip().lower()
        if "software" in low:
            if "on" in low:
                return True
            if "off" in low:
                return False
    return None  # no Radio status line (e.g. the interface does not support it)


# PowerShell uses the WinRT Radio API to turn Wi-Fi back on when it was turned
# off in software (the Windows Wi-Fi toggle). This is the only way that needs
# no GUI app; it is transparent and bypasses nothing.
_RADIO_ON_PS = r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | ? { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op,$t){ $m=$asTask.MakeGenericMethod($t); $k=$m.Invoke($null,@($op)); $k.Wait(); $k.Result }
[void][Windows.Devices.Radios.Radio,Windows.System.Devices,ContentType=WindowsRuntime]
$null = Await ([Windows.Devices.Radios.Radio]::RequestAccessAsync()) ([Windows.Devices.Radios.RadioAccessStatus])
$radios = Await ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])
$wifi = $radios | ? { $_.Kind -eq 'WiFi' }
if ($wifi) { $null = Await ($wifi.SetStateAsync('On')) ([Windows.Devices.Radios.RadioAccessStatus]); 'ON' } else { 'NOWIFI' }
"""


def enable_wifi_radio(interface="Wi-Fi", timeout=8):
    """Turn the Wi-Fi radio back on (Software On) via WinRT. Returns True if it is on."""
    if radio_software_on(interface) is True:
        return True
    proc = _powershell(_RADIO_ON_PS)
    out = (proc.stdout or "") + (proc.stderr or "")
    if "NOWIFI" in out:
        raise RuntimeError("No Wi-Fi radio found on this machine.")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if radio_software_on(interface) is True:
            return True
        time.sleep(1)
    return radio_software_on(interface) is True


def _profile_exists(ssid):
    """True if a profile named exactly `ssid` exists (lines like 'All User Profile : NAME')."""
    _, out = _run(["netsh", "wlan", "show", "profiles"])
    for line in out.splitlines():
        key, sep, name = line.partition(":")
        if sep and "profile" in key.lower() and name.strip().lower() == ssid.lower():
            return True
    return False


def _add_profile(ssid, password):
    """Create a WPA2PSK profile from the password (write a temp file, netsh add, delete the file)."""
    import os
    import tempfile

    from xml.sax.saxutils import escape

    xml = _PROFILE_XML.format(ssid=escape(ssid), password=escape(password))
    fd, path = tempfile.mkstemp(suffix=".xml", text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(xml)
        rc, out = _run(["netsh", "wlan", "add", "profile", "filename=" + path, "user=all"])
        if rc != 0:
            raise RuntimeError("netsh add profile failed: " + out.strip())
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def connect_wifi(ssid, password=None, interface="Wi-Fi", timeout=20):
    """Make sure `interface` is connected to `ssid`; return the Wi-Fi adapter's IPv4.

    Logic (auto-connect, password optional):
      1. If already connected to ssid with an IPv4 -> return it.
      2. If there is no profile and a password is given -> create a WPA2PSK profile.
      3. netsh wlan connect, then wait up to `timeout` seconds for an IP.

    Raises RuntimeError with a clear message if it cannot connect / get an IP.
    """
    # 1. Already connected?
    if get_current_ssid(interface) == ssid:
        ip = find_wifi_ip(interface)
        if ip:
            return ip

    # 1b. Radio turned off in software -> netsh connect fails with 0x80342002. Turn it back on.
    if radio_software_on(interface) is False:
        if not enable_wifi_radio(interface):
            raise RuntimeError(
                "Wi-Fi radio is OFF (Software Off) and could not be turned on automatically. "
                "Turn Wi-Fi on in Windows quick settings and run again."
            )

    # 2. No profile -> a password is needed to create one.
    if not _profile_exists(ssid):
        if not password:
            raise RuntimeError(
                "No profile for SSID '%s' and no password in config. "
                "Set 'wifi.password' in config.yaml and run again." % ssid
            )
        _add_profile(ssid, password)

    # 3. Connect and wait for an IP.
    rc, out = _run(["netsh", "wlan", "connect", "name=" + ssid, "interface=" + interface])
    if rc != 0:
        raise RuntimeError("netsh connect failed: " + out.strip())

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if get_current_ssid(interface) == ssid:
            ip = find_wifi_ip(interface)
            if ip:
                return ip
        time.sleep(1)

    raise RuntimeError(
        "Connected to '%s' but got no IPv4 after %ds (check the password/signal)."
        % (ssid, timeout)
    )


# ---------------------------------------------------------------------------
# Interface metric management (so LAN/corporate becomes the default route)
# ---------------------------------------------------------------------------
#
# By default, right after Wi-Fi connects, Windows tends to pick Wi-Fi as the
# default route (lower metric). For "every other app uses LAN, only the browser
# uses Wi-Fi", LAN must be the default -> temporarily raise the Wi-Fi metric.
# This is a system setting change (interface metric) but it is reversible
# (back to AutomaticMetric). Needs admin rights. Does NOT touch the default
# gateway or add manual routes.


def is_admin():
    """True if the process runs with admin rights (needed to change the metric)."""
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _powershell(cmd, alias=None):
    """Run a PowerShell command. `alias` reaches it as $env:NC_ALIAS, never spliced
    into the command text, so a quote in an interface name cannot inject code."""
    import os

    env = dict(os.environ)
    if alias is not None:
        env["NC_ALIAS"] = alias
    return subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
        capture_output=True, text=True, errors="ignore", env=env,
    )


def set_interface_metric(alias, metric):
    """Set a static interface metric (disables AutomaticMetric). Returns True on success."""
    cmd = (
        "Set-NetIPInterface -InterfaceAlias $env:NC_ALIAS -AddressFamily IPv4 "
        "-InterfaceMetric %d" % int(metric)
    )
    return _powershell(cmd, alias).returncode == 0


def restore_interface_metric(alias):
    """Set the interface back to AutomaticMetric (original state). Returns True on success."""
    cmd = "Set-NetIPInterface -InterfaceAlias $env:NC_ALIAS -AddressFamily IPv4 -AutomaticMetric Enabled"
    return _powershell(cmd, alias).returncode == 0


def default_route_interface():
    """Name of the interface Windows uses to reach the Internet (to check LAN vs Wi-Fi)."""
    cmd = (
        "(Find-NetRoute -RemoteIPAddress '1.1.1.1' | "
        "Select-Object -First 1 -ExpandProperty InterfaceAlias)"
    )
    return (_powershell(cmd).stdout or "").strip() or None


def _main():
    print("=== Adapters (psutil) ===")
    for ad in list_adapters():
        up = "up" if ad["is_up"] else "down"
        print("  %-28s %-16s [%s]" % (ad["name"], ad["ipv4"] or "-", up))
    print()
    wifi = find_wifi_ip()
    lan = find_lan_ip()
    print("Wi-Fi IP : %s" % (wifi or "(not found)"))
    print("LAN  IP  : %s" % (lan or "(not found)"))
    cur = get_current_ssid()
    print("Current SSID (Wi-Fi): %s" % (cur or "(not connected)"))
    wired = find_wired_cus("172.16.0.0/12")
    print("Wired CUS (172.16.0.0/12): %s" % ("%s %s" % wired if wired else "(none)"))


if __name__ == "__main__":
    _main()
