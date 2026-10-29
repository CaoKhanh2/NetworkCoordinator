"""CUS transport detection and metric rules, with the OS calls faked.

Run: .venv\\Scripts\\python.exe -m unittest discover -s tests
"""

import unittest
from unittest import mock

from core import coordinator, netdetect

WLAN_OUT = "    Name                   : Wi-Fi\n    SSID                   : VH_P1_CUST\n"


def cfg(iface="Wi-Fi"):
    c = coordinator.load_config(None)
    c["wifi"].update(interface=iface, ssid="VH_P1_CUST")
    c["routing"]["prefer_lan_default"] = True
    return c


class Net:
    """Fake adapters + Wi-Fi state; patches netdetect for one test."""

    def __init__(self, adapters, ssid=None):
        self.adapters = adapters  # {name: ip or None}
        self.ssid = ssid
        self.metrics = []

    def __enter__(self):
        netdetect._wlan_names = None
        lst = lambda: [{"name": n, "ipv4": ip, "is_up": ip is not None} for n, ip in self.adapters.items()]
        self.patches = [
            mock.patch.object(netdetect, "list_adapters", lst),
            mock.patch.object(netdetect, "get_current_ssid", lambda iface="Wi-Fi": self.ssid),
            mock.patch.object(netdetect, "_run", lambda cmd: (0, WLAN_OUT)),
            mock.patch.object(netdetect, "connect_wifi", mock.Mock(side_effect=AssertionError("must not connect"))),
            mock.patch.object(netdetect, "is_admin", lambda: True),
            mock.patch.object(netdetect, "set_interface_metric", lambda a, m: self.metrics.append(a) or True),
            mock.patch.object(netdetect, "default_route_interface", lambda: "Ethernet"),
        ]
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in self.patches:
            p.stop()


class CusTransport(unittest.TestCase):
    def test_dual_nic_wifi_raises_wifi_metric(self):
        with Net({"Ethernet": "10.114.119.231", "Wi-Fi": "172.16.21.18"}, ssid="VH_P1_CUST") as net:
            c = cfg()
            cus = coordinator.resolve_cus(c)
            self.assertEqual((cus["kind"], cus["iface"], cus["ip"]), ("wifi", "Wi-Fi", "172.16.21.18"))
            corp = netdetect.find_corp_lan(cus["iface"], c["routing"]["cus_subnet"])
            self.assertEqual(corp, ("Ethernet", "10.114.119.231"))
            self.assertEqual(coordinator._apply_lan_default(c, cus, corp), "Wi-Fi")
            self.assertEqual(net.metrics, ["Wi-Fi"])

    def test_configured_wired_cus_skips_netsh_connect(self):
        with Net({"Ethernet": "10.114.119.231", "Ethernet 2": "172.16.5.9", "Wi-Fi": None}) as net:
            c = cfg("Ethernet 2")
            cus = coordinator.resolve_cus(c)
            self.assertEqual((cus["kind"], cus["iface"], cus["ip"]), ("lan", "Ethernet 2", "172.16.5.9"))
            # "Ethernet" must not be confused with "Ethernet 2" (exact names).
            corp = netdetect.find_corp_lan(cus["iface"], c["routing"]["cus_subnet"])
            self.assertEqual(corp, ("Ethernet", "10.114.119.231"))
            self.assertEqual(coordinator._apply_lan_default(c, cus, corp), "Ethernet 2")
            self.assertEqual(net.metrics, ["Ethernet 2"])

    def test_wifi_down_falls_back_to_wired_cus_subnet(self):
        with Net({"Ethernet": "10.114.119.231", "Ethernet 2": "172.16.5.9", "Wi-Fi": None}):
            cus = coordinator.resolve_cus(cfg())
            self.assertEqual((cus["kind"], cus["iface"]), ("lan", "Ethernet 2"))

    def test_single_nic_leaves_metric_alone(self):
        with Net({"Ethernet 2": "172.16.5.9", "Wi-Fi": None}) as net:
            c = cfg()
            cus = coordinator.resolve_cus(c)
            corp = netdetect.find_corp_lan(cus["iface"], c["routing"]["cus_subnet"])
            self.assertIsNone(corp)
            self.assertIsNone(coordinator._apply_lan_default(c, cus, corp))
            self.assertEqual(net.metrics, [])

    def test_wired_cus_without_ip_is_a_clear_error(self):
        with Net({"Ethernet": "10.114.119.231", "Ethernet 2": None}):
            with self.assertRaisesRegex(RuntimeError, "Ethernet 2.*no IPv4"):
                coordinator.resolve_cus(cfg("Ethernet 2"))

    def test_monitor_follows_wired_cable_and_reasserts_metric(self):
        with Net({"Ethernet": "10.114.119.231", "Ethernet 2": "172.16.5.9"}) as net:
            c = cfg("Ethernet 2")
            state = coordinator.resolve_cus(c)
            net.adapters["Ethernet 2"] = None  # cable unplugged
            self.assertIn("lost its IP", coordinator._check_and_recover_cus(c, state, "Ethernet 2"))
            self.assertIsNone(state["ip"])
            net.adapters["Ethernet 2"] = "172.16.5.20"  # plugged back, new lease
            self.assertIn("172.16.5.20", coordinator._check_and_recover_cus(c, state, "Ethernet 2"))
            self.assertEqual(state["ip"], "172.16.5.20")
            self.assertEqual(net.metrics, ["Ethernet 2"])
            self.assertIsNone(coordinator._check_and_recover_cus(c, state, "Ethernet 2"))


if __name__ == "__main__":
    unittest.main()
