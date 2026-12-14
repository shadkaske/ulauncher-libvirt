"""Tests for main.py against Ulauncher's real v6 extension API.

Skipped when the API can't be imported: install Ulauncher 6, or point
ULAUNCHER_SRC at an unpacked Ulauncher 6 source tree. The extension is
built on one end of a socketpair, as Ulauncher would start it, and its
handlers are called directly; listing and launching are stubbed.
"""

from __future__ import annotations

import json
import os
import socket
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
if os.environ.get("ULAUNCHER_SRC"):
    sys.path.insert(0, os.environ["ULAUNCHER_SRC"])

try:
    from ulauncher import api_version
    from ulauncher.api import Result  # noqa: F401
except ImportError as exc:  # pragma: no cover - depends on the machine
    raise unittest.SkipTest(f"Ulauncher's API is not importable: {exc}") from exc

import libvirt_vms as lv  # noqa: E402

SYSTEM = "qemu:///system"
SESSION = "qemu:///session"
VMS = [
    lv.Vm("build-vm", "running", SYSTEM),
    lv.Vm("intune-vm", "shut off", SYSTEM),
    lv.Vm("iso-test", "shut off", SESSION),
]


class ExtensionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sockets = socket.socketpair()
        env = {
            "SOCKETPAIR_FD": str(cls.sockets[0].fileno()),
            "ULAUNCHER_EXTENSION_ID": "com.github.shadkaske.ulauncher-libvirt",
            "EXTENSION_PREFERENCES": json.dumps({"uris": f"{SYSTEM} {SESSION}", "network": "default"}),
        }
        with mock.patch.dict(os.environ, env):
            import main

            cls.main = main
            cls.ext = main.LibvirtExtension()

    @classmethod
    def tearDownClass(cls):
        for s in cls.sockets:
            s.close()

    def test_manifest_targets_this_api(self):
        from ulauncher.modes.extensions.extension_manifest import ExtensionManifest

        manifest = ExtensionManifest.load(str(ROOT / "manifest.json"))
        manifest.validate()
        manifest.check_compatibility()
        self.assertTrue(manifest.supports_current_api(), api_version)
        self.assertEqual(manifest.triggers["vm"].default_keyword, "vm")

    def on_input(self, query, vms=VMS, missing=()):
        with mock.patch.object(lv, "missing_tools", return_value=list(missing)), mock.patch.object(
            lv, "list_vms", return_value=list(vms)
        ) as list_vms:
            results = list(self.ext.on_input(query, "vm"))
        return results, list_vms

    def test_lists_vms_from_the_preferred_uris(self):
        results, list_vms = self.on_input("")
        list_vms.assert_called_once_with([SYSTEM, SESSION])
        self.assertEqual([r.name for r in results], ["build-vm", "intune-vm", "iso-test"])
        self.assertEqual(results[2].description, "shut off, session")
        self.assertEqual(list(results[0].actions), ["console", "shutdown"])
        self.assertEqual(results[0].actions["console"]["name"], "Open console")
        self.assertEqual(results[1].actions["console"]["name"], "Start and open console")

    def test_filters_by_query(self):
        results, _ = self.on_input("intune")
        self.assertEqual([r.name for r in results], ["intune-vm"])

    def test_no_match_shows_a_result_without_actions(self):
        results, _ = self.on_input("nothing-like-this")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].actions, {})

    def test_missing_tools_are_reported(self):
        results, list_vms = self.on_input("", missing=["virt-manager"])
        list_vms.assert_not_called()
        self.assertEqual(len(results), 1)
        self.assertIn("virt-manager", results[0].description)
        self.assertEqual(results[0].actions, {})

    def test_activation_spawns_the_action_and_closes_the_window(self):
        from ulauncher.api import effects

        results, _ = self.on_input("iso")
        with mock.patch.object(lv, "spawn") as spawn:
            effect = self.ext.on_result_activation("console", results[0])
        spawn.assert_called_once_with(lv.action_argv("console", VMS[2], "default"))
        self.assertEqual(effect, effects.close_window())


if __name__ == "__main__":
    unittest.main()
