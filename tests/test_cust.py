"""cust.py launch rules for VS Code and batch-file quoting. No VS Code is started."""

import os
import subprocess
import tempfile
import unittest
from unittest import mock

from core import coordinator, cust


class VSCodeTest(unittest.TestCase):
    def setUp(self):
        self.cfg = coordinator.load_config(None)

    def launch(self, conflict, *args):
        with mock.patch.object(cust, "_proxy_reachable", return_value=True), \
                mock.patch.object(cust.coordinator, "load_config", return_value=self.cfg), \
                mock.patch.object(cust, "vscode_conflict", return_value=conflict), \
                mock.patch.object(cust, "_spawn", return_value=0) as spawn:
            return cust.main(list(args)), spawn

    def test_gets_proxy_flags_and_env(self):
        rc, spawn = self.launch(False, "vscode", "D:\\my repo")
        argv, env = spawn.call_args[0]
        self.assertEqual(rc, 0)
        self.assertEqual(argv[:2], ["code", "D:\\my repo"])
        self.assertIn("--proxy-server=http://127.0.0.1:1081", argv)
        self.assertIn("10.0.0.0/8", argv[-1])
        self.assertEqual(env["HTTPS_PROXY"], "http://127.0.0.1:1081")

    def test_refuses_when_already_open(self):
        rc, spawn = self.launch(True, "vscode")
        self.assertEqual(rc, 2)
        spawn.assert_not_called()

    def test_other_apps_get_no_flags(self):
        _, spawn = self.launch(True, "zed")
        self.assertEqual(spawn.call_args[0][0], ["zed"])

    def test_conflict_reads_lock(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, APPDATA=d):
            self.assertFalse(cust.vscode_conflict(["code"]))  # no lock
            os.mkdir(os.path.join(d, "Code"))
            with open(os.path.join(d, "Code", "code.lock"), "w") as f:
                f.write(str(os.getpid()))
            self.assertFalse(cust.vscode_conflict(["code"]))  # PID reused by another program
            with mock.patch.object(cust.psutil, "Process") as proc:
                proc.return_value.name.return_value = "Code.exe"
                self.assertTrue(cust.vscode_conflict(["code"]))
                self.assertFalse(cust.vscode_conflict(["code", "--user-data-dir=X"]))


class BatchQuotingTest(unittest.TestCase):
    def test_spaces_in_script_and_argument(self):
        with tempfile.TemporaryDirectory(prefix="with space ") as d:
            bat = os.path.join(d, "echo args.cmd")
            with open(bat, "w") as f:
                f.write("@echo %*\n")
            out = subprocess.run(cust._resolve_argv([bat, "my repo", "--x=a;b"]), capture_output=True, text=True)
        self.assertEqual(out.stdout.strip(), '"my repo" --x=a;b')


if __name__ == "__main__":
    unittest.main()
