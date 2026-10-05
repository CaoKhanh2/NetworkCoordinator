"""Do adapter mang va IPv4, + helper ket noi Wi-Fi theo SSID.

Phan detection (spec 5.2): dua tren psutil.net_if_addrs() + net_if_stats().
  - Bo qua dia chi APIPA (169.254.*) va loopback.
  - find_wifi_ip(hint="Wi-Fi"): IPv4 cua interface co ten chua hint.
  - find_lan_ip(): tuong tu cho card Ethernet (chi de hien thi/doi chieu).

Phan ket noi Wi-Fi (mo rong ngoai plan goc, theo quyet dinh "auto-connect,
password optional"): neu may da co profile/dang noi SSID thi dung luon; chi khi
chua co profile moi dung password de tao profile WPA2PSK roi connect. Toan bo
dung netsh wlan -> KHONG dung toi routing table / default gateway.

Moi thong bao runtime giu ASCII-only de tranh crash console cp1252 tren Windows.
"""

import socket
import subprocess
import sys
import time

try:
    import psutil
except ImportError:  # pragma: no cover - thong bao ro rang neu thieu dep
    print("[netdetect] thieu psutil. Chay: uv add psutil --native-tls", file=sys.stderr)
    raise

# Cac ten interface thuong gap cho card co day (de doan LAN).
_LAN_HINTS = ("Ethernet", "Local Area Connection", "eth")

# Adapter ao / khong phai card vat ly thuc -> loai khi doan LAN (tranh chon nham
# vEthernet cua Hyper-V/WSL, VPN, VirtualBox...).
_VIRTUAL_HINTS = (
    "vethernet", "virtual", "hyper-v", "wsl", "vmware", "vbox", "virtualbox",
    "loopback", "default switch", "bluetooth", "tap-", "tun", "vpn",
)


def _is_virtual(name):
    low = name.lower()
    return any(h in low for h in _VIRTUAL_HINTS)


def _is_usable_ipv4(ip):
    """Loai loopback va APIPA (169.254.*)."""
    if not ip:
        return False
    if ip.startswith("127.") or ip.startswith("169.254."):
        return False
    return True


def list_adapters():
    """Tra ve list[{name, ipv4, is_up}] cho moi interface co IPv4 dung duoc.

    Interface khong co IPv4 hop le se co ipv4=None nhung van liet ke (de debug).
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
    """Tim IPv4 cua interface dau tien co ten chua mot trong cac hint (case-insensitive).

    skip_virtual=True -> bo qua adapter ao (vEthernet/WSL/VPN...) de doan LAN that.
    """
    hints_low = [h.lower() for h in hints]
    candidates = list_adapters()
    # Uu tien interface dang up + co IPv4.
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
    """IPv4 cua card Wi-Fi (interface co ten chua `hint`). None neu khong thay."""
    return _find_ip_by_hints([hint])


def find_lan_ip(hint=None):
    """IPv4 cua card Ethernet/LAN. `hint` override ten interface neu can."""
    hints = [hint] if hint else list(_LAN_HINTS)
    return _find_ip_by_hints(hints, skip_virtual=True)


# ---------------------------------------------------------------------------
# Phan ket noi Wi-Fi qua netsh (Windows)
# ---------------------------------------------------------------------------

# Profile WPA2-PSK toi gian. {ssid} va {password} duoc chen vao.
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
    """Chay netsh, tra ve (returncode, stdout+stderr). Khong nem loi."""
    proc = subprocess.run(
        cmd, capture_output=True, text=True, errors="ignore"
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def get_current_ssid(interface="Wi-Fi"):
    """SSID hien dang ket noi tren `interface`, hoac None neu chua noi."""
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
    """True neu radio Wi-Fi dang bat (Software On). None neu khong xac dinh duoc."""
    _, out = _run(["netsh", "wlan", "show", "interfaces"])
    for line in out.splitlines():
        low = line.strip().lower()
        if "software" in low:
            if "on" in low:
                return True
            if "off" in low:
                return False
    return None  # khong thay dong Radio status (vd interface khong ho tro)


# PowerShell dung WinRT Radio API de bat lai Wi-Fi khi bi tat bang software
# (toggle Wi-Fi cua Windows). Day la cach duy nhat khong can app GUI; van minh
# bach, khong ne tranh gi.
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
    """Bat lai radio Wi-Fi (Software On) qua WinRT. Tra ve True neu da bat duoc."""
    if radio_software_on(interface) is True:
        return True
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", _RADIO_ON_PS],
        capture_output=True, text=True, errors="ignore",
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    if "NOWIFI" in out:
        raise RuntimeError("Khong tim thay radio Wi-Fi tren may.")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if radio_software_on(interface) is True:
            return True
        time.sleep(1)
    return radio_software_on(interface) is True


def _profile_exists(ssid):
    _, out = _run(["netsh", "wlan", "show", "profiles"])
    return ssid.lower() in out.lower()


def _add_profile(ssid, password):
    """Tao profile WPA2PSK tu password (ghi file tam, netsh add, xoa file)."""
    import os
    import tempfile

    xml = _PROFILE_XML.format(ssid=ssid, password=password)
    fd, path = tempfile.mkstemp(suffix=".xml", text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(xml)
        rc, out = _run(["netsh", "wlan", "add", "profile", "filename=" + path, "user=all"])
        if rc != 0:
            raise RuntimeError("netsh add profile that bai: " + out.strip())
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def connect_wifi(ssid, password=None, interface="Wi-Fi", timeout=20):
    """Bao dam `interface` da ket noi `ssid`, tra ve IPv4 cua card Wi-Fi.

    Logic (auto-connect, password optional):
      1. Neu dang noi dung ssid va da co IPv4 -> tra ve luon.
      2. Neu chua co profile va co password -> tao profile WPA2PSK.
      3. netsh wlan connect, doi toi `timeout` giay de cap IP.

    Nem RuntimeError voi thong bao ro neu khong the ket noi / khong lay duoc IP.
    """
    # 1. Da noi san?
    if get_current_ssid(interface) == ssid:
        ip = find_wifi_ip(interface)
        if ip:
            return ip

    # 1b. Radio bi tat bang software -> netsh connect se loi 0x80342002. Bat lai.
    if radio_software_on(interface) is False:
        if not enable_wifi_radio(interface):
            raise RuntimeError(
                "Radio Wi-Fi dang TAT (Software Off) va khong tu bat duoc. "
                "Hay bat Wi-Fi trong Windows quick settings roi chay lai."
            )

    # 2. Chua co profile -> can password de tao.
    if not _profile_exists(ssid):
        if not password:
            raise RuntimeError(
                "Chua co profile cho SSID '%s' va config khong co password. "
                "Dien 'wifi.password' trong config.yaml roi chay lai." % ssid
            )
        _add_profile(ssid, password)

    # 3. Connect + cho cap IP.
    rc, out = _run(["netsh", "wlan", "connect", "name=" + ssid, "interface=" + interface])
    if rc != 0:
        raise RuntimeError("netsh connect that bai: " + out.strip())

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if get_current_ssid(interface) == ssid:
            ip = find_wifi_ip(interface)
            if ip:
                return ip
        time.sleep(1)

    raise RuntimeError(
        "Ket noi '%s' nhung khong lay duoc IPv4 sau %ds (kiem tra mat khau/tin hieu)."
        % (ssid, timeout)
    )


# ---------------------------------------------------------------------------
# Quan ly interface metric (de LAN/cong ty thanh duong mac dinh)
# ---------------------------------------------------------------------------
#
# Mac dinh khi Wi-Fi vua noi, Windows hay chon Wi-Fi lam default route (metric
# thap hon). De "moi app khac di LAN, chi browser di Wi-Fi" thi LAN phai la
# default -> tam nang metric Wi-Fi len cao. Day la thay doi cau hinh he thong
# (interface metric) nhung dao nguoc duoc (tra ve AutomaticMetric). Can quyen
# admin. KHONG dung toi default gateway hay route table thu cong.


def is_admin():
    """True neu tien trinh dang chay voi quyen admin (can de doi metric)."""
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def set_interface_metric(alias, metric):
    """Dat interface metric tinh (tat AutomaticMetric). Tra ve True neu OK."""
    cmd = (
        "Set-NetIPInterface -InterfaceAlias '%s' -AddressFamily IPv4 "
        "-InterfaceMetric %d" % (alias, int(metric))
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
        capture_output=True, text=True, errors="ignore",
    )
    return proc.returncode == 0


def restore_interface_metric(alias):
    """Tra interface ve AutomaticMetric (nguyen trang). Tra ve True neu OK."""
    cmd = (
        "Set-NetIPInterface -InterfaceAlias '%s' -AddressFamily IPv4 "
        "-AutomaticMetric Enabled" % alias
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
        capture_output=True, text=True, errors="ignore",
    )
    return proc.returncode == 0


def default_route_interface():
    """Ten interface Windows dung de di Internet (doi chieu LAN/Wi-Fi)."""
    cmd = (
        "(Find-NetRoute -RemoteIPAddress '1.1.1.1' | "
        "Select-Object -First 1 -ExpandProperty InterfaceAlias)"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
        capture_output=True, text=True, errors="ignore",
    )
    return (proc.stdout or "").strip() or None


def _main():
    print("=== Adapters (psutil) ===")
    for ad in list_adapters():
        up = "up" if ad["is_up"] else "down"
        print("  %-28s %-16s [%s]" % (ad["name"], ad["ipv4"] or "-", up))
    print()
    wifi = find_wifi_ip()
    lan = find_lan_ip()
    print("Wi-Fi IP : %s" % (wifi or "(khong tim thay)"))
    print("LAN  IP  : %s" % (lan or "(khong tim thay)"))
    cur = get_current_ssid()
    print("SSID hien tai (Wi-Fi): %s" % (cur or "(chua noi)"))


if __name__ == "__main__":
    _main()
