"""Injection/escaping guards in netdetect, with the OS calls faked."""

import unittest
from unittest import mock

from core import netdetect

PROFILES_OUT = """
User profiles
-------------
    All User Profile     : VH_P1_CUST
    All User Profile     : Home & Co
"""

EVIL_ALIAS = "Wi-Fi'; Remove-Item C:\\x; '"


class PowerShellAliasTest(unittest.TestCase):
    def test_alias_goes_through_env_not_command_text(self):
        with mock.patch.object(netdetect.subprocess, "run") as run:
            run.return_value.returncode = 0
            netdetect.set_interface_metric(EVIL_ALIAS, 700)
            netdetect.restore_interface_metric(EVIL_ALIAS)
        for call in run.call_args_list:
            cmd = call.args[0][-1]
            self.assertNotIn("Remove-Item", cmd)
            self.assertIn("$env:NC_ALIAS", cmd)
            self.assertEqual(call.kwargs["env"]["NC_ALIAS"], EVIL_ALIAS)


class ProfileMatchTest(unittest.TestCase):
    def test_exact_name_only(self):
        with mock.patch.object(netdetect, "_run", lambda cmd: (0, PROFILES_OUT)):
            self.assertTrue(netdetect._profile_exists("VH_P1_CUST"))
            self.assertTrue(netdetect._profile_exists("home & co"))
            self.assertFalse(netdetect._profile_exists("VH"))
            self.assertFalse(netdetect._profile_exists("Profile"))


class ProfileXmlTest(unittest.TestCase):
    def test_special_chars_are_escaped(self):
        written = {}

        def fake_run(cmd):
            path = cmd[-2].split("=", 1)[1]
            with open(path, encoding="utf-8") as f:
                written["xml"] = f.read()
            return 0, ""

        with mock.patch.object(netdetect, "_run", fake_run):
            netdetect._add_profile("A&B", "p<w>&d")
        import xml.etree.ElementTree as ET

        root = ET.fromstring(written["xml"])  # raises if the XML is malformed
        ns = {"w": "http://www.microsoft.com/networking/WLAN/profile/v1"}
        self.assertEqual(root.find("w:name", ns).text, "A&B")
        self.assertEqual(root.find(".//w:keyMaterial", ns).text, "p<w>&d")


if __name__ == "__main__":
    unittest.main()
