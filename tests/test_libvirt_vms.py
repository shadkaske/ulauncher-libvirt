"""Tests for libvirt_vms: parsing, sorting, filtering and the action script.

The action script runs for real against stub virsh, virt-manager and
notify-send on PATH, which log their arguments; nothing touches libvirt.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import libvirt_vms as lv  # noqa: E402

SYSTEM = "qemu:///system"
SESSION = "qemu:///session"

LIST_SYSTEM = """\
 Id   Name          State
-------------------------------
 1    build-vm      running
 -    intune-vm     shut off
 -    Win 11 Test   shut off
 3    paused-one    paused

"""

LIST_SESSION = """\
 Id   Name       State
--------------------------
 -    iso-test   shut off

"""


def fake_run(outputs: dict[str, tuple[int, str]]):
    """A subprocess.run stand-in: `virsh --connect <uri> list --all` gives outputs[uri]."""

    def run(argv, **_kwargs):
        uri = argv[argv.index("--connect") + 1]
        rc, out = outputs.get(uri, (1, ""))
        return subprocess.CompletedProcess(argv, rc, stdout=out, stderr="")

    return run


class ParseListTest(unittest.TestCase):
    def test_states_and_names_with_spaces(self):
        vms = lv.parse_list(LIST_SYSTEM, SYSTEM)
        self.assertEqual(
            [(v.name, v.state) for v in vms],
            [
                ("build-vm", "running"),
                ("intune-vm", "shut off"),
                ("Win 11 Test", "shut off"),
                ("paused-one", "paused"),
            ],
        )
        self.assertTrue(all(v.uri == SYSTEM for v in vms))

    def test_empty_list(self):
        header_only = " Id   Name   State\n--------------------\n\n"
        self.assertEqual(lv.parse_list(header_only, SYSTEM), [])
        self.assertEqual(lv.parse_list("", SYSTEM), [])


class ListVmsTest(unittest.TestCase):
    def test_running_first_then_name_and_session_vms_included(self):
        run = fake_run({SYSTEM: (0, LIST_SYSTEM), SESSION: (0, LIST_SESSION)})
        vms = lv.list_vms([SYSTEM, SESSION], run=run)
        self.assertEqual(
            [v.name for v in vms],
            ["build-vm", "intune-vm", "iso-test", "paused-one", "Win 11 Test"],
        )

    def test_unreachable_uri_is_skipped(self):
        run = fake_run({SYSTEM: (0, LIST_SYSTEM), SESSION: (1, "")})
        vms = lv.list_vms([SYSTEM, SESSION], run=run)
        self.assertEqual({v.uri for v in vms}, {SYSTEM})

    def test_missing_virsh_gives_no_vms(self):
        def run(argv, **_kwargs):
            raise FileNotFoundError(argv[0])

        self.assertEqual(lv.list_vms([SYSTEM], run=run), [])


class VmTest(unittest.TestCase):
    def test_label_tags_session_vms(self):
        self.assertEqual(lv.Vm("a", "running", SYSTEM).label, "running")
        self.assertEqual(lv.Vm("a", "shut off", SESSION).label, "shut off, session")

    def test_matches_every_word_case_insensitively(self):
        vm = lv.Vm("Win 11 Test", "shut off", SESSION)
        self.assertTrue(lv.matches(vm, ""))
        self.assertTrue(lv.matches(vm, "  "))
        self.assertTrue(lv.matches(vm, "win test"))
        self.assertTrue(lv.matches(vm, "TEST 11"))
        self.assertTrue(lv.matches(vm, "session"))
        self.assertFalse(lv.matches(vm, "win build"))

    def test_actions_depend_on_state(self):
        self.assertEqual(list(lv.Vm("a", "running", SYSTEM).actions), ["console", "shutdown"])
        self.assertEqual(list(lv.Vm("a", "shut off", SYSTEM).actions), ["console", "start"])
        self.assertEqual(list(lv.Vm("a", "paused", SYSTEM).actions), ["console"])

    def test_unknown_action_is_rejected(self):
        with self.assertRaises(ValueError):
            lv.action_argv("reboot", lv.Vm("a", "running", SYSTEM), "default")


STUB_VIRSH = r"""#!/bin/bash
# Logs its arguments; answers from files in $STUB_DIR.
echo "virsh $*" >> "$STUB_DIR/log"
case "$*" in
  *" net-list --name") cat "$STUB_DIR/nets" 2>/dev/null ;;
  *" domstate "*) cat "$STUB_DIR/state" ;;
  *" start "*|*" shutdown "*|*" net-start "*)
    if [ -f "$STUB_DIR/fail" ]; then echo "error: $(cat "$STUB_DIR/fail")" >&2; exit 1; fi ;;
esac
"""

STUB_LOGGER = """#!/bin/bash
echo "$(basename "$0") $*" >> "$STUB_DIR/log"
"""


class ActionScriptTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        bin_dir = self.dir / "bin"
        bin_dir.mkdir()
        for name, body in [
            ("virsh", STUB_VIRSH),
            ("virt-manager", STUB_LOGGER),
            ("notify-send", STUB_LOGGER),
        ]:
            path = bin_dir / name
            path.write_text(body)
            path.chmod(0o755)
        self.env = {**os.environ, "PATH": f"{bin_dir}:/usr/bin:/bin", "STUB_DIR": str(self.dir)}

    def tearDown(self):
        self.tmp.cleanup()

    def given(self, state="shut off", nets="default\n", fail=None):
        (self.dir / "state").write_text(state + "\n")
        (self.dir / "nets").write_text(nets)
        if fail:
            (self.dir / "fail").write_text(fail)

    def run_action(self, action, vm, network="default"):
        argv = lv.action_argv(action, vm, network)
        proc = subprocess.run(argv, env=self.env, capture_output=True, text=True, timeout=10)
        log = (self.dir / "log").read_text().splitlines() if (self.dir / "log").exists() else []
        return proc.returncode, log

    def test_console_starts_network_and_vm_then_opens_console(self):
        self.given(state="shut off", nets="")
        rc, log = self.run_action("console", lv.Vm("build-vm", "shut off", SYSTEM))
        self.assertEqual(rc, 0)
        self.assertEqual(
            log,
            [
                f"virsh --connect {SYSTEM} net-list --name",
                f"virsh --connect {SYSTEM} net-start default",
                f"virsh --connect {SYSTEM} domstate build-vm",
                f"virsh --connect {SYSTEM} start build-vm",
                f"virt-manager --connect={SYSTEM} --show-domain-console build-vm",
            ],
        )

    def test_console_on_running_vm_only_opens_console(self):
        self.given(state="running", nets="default\n")
        rc, log = self.run_action("console", lv.Vm("Win 11 Test", "running", SYSTEM))
        self.assertEqual(rc, 0)
        self.assertNotIn(f"virsh --connect {SYSTEM} net-start default", log)
        self.assertFalse(any(" start " in line for line in log))
        self.assertEqual(log[-1], f"virt-manager --connect={SYSTEM} --show-domain-console Win 11 Test")

    def test_session_vm_leaves_networks_alone(self):
        self.given(state="shut off", nets="")
        rc, log = self.run_action("console", lv.Vm("iso-test", "shut off", SESSION))
        self.assertEqual(rc, 0)
        self.assertFalse(any("net-" in line for line in log))
        self.assertIn(f"virsh --connect {SESSION} start iso-test", log)

    def test_empty_network_preference_skips_the_network(self):
        self.given(state="shut off", nets="")
        rc, log = self.run_action("start", lv.Vm("build-vm", "shut off", SYSTEM), network="")
        self.assertEqual(rc, 0)
        self.assertFalse(any("net-" in line for line in log))

    def test_start_does_not_open_console(self):
        self.given(state="shut off")
        rc, log = self.run_action("start", lv.Vm("build-vm", "shut off", SYSTEM))
        self.assertEqual(rc, 0)
        self.assertIn(f"virsh --connect {SYSTEM} start build-vm", log)
        self.assertFalse(any(line.startswith("virt-manager") for line in log))

    def test_shutdown(self):
        self.given(state="running")
        rc, log = self.run_action("shutdown", lv.Vm("build-vm", "running", SYSTEM))
        self.assertEqual(rc, 0)
        self.assertEqual(log, [f"virsh --connect {SYSTEM} shutdown build-vm"])

    def test_failed_start_notifies_and_opens_nothing(self):
        self.given(state="shut off", fail="Requested operation is not valid")
        rc, log = self.run_action("console", lv.Vm("build-vm", "shut off", SYSTEM))
        self.assertEqual(rc, 1)
        self.assertFalse(any(line.startswith("virt-manager") for line in log))
        notes = [line for line in log if line.startswith("notify-send")]
        self.assertEqual(len(notes), 1)
        self.assertIn("build-vm", notes[0])
        self.assertIn("Requested operation is not valid", notes[0])

    def test_names_are_passed_as_arguments_not_code(self):
        name = "x'; touch pwned; '"
        self.given(state="running")
        rc, _log = self.run_action("console", lv.Vm(name, "running", SESSION))
        self.assertEqual(rc, 0)
        self.assertFalse((self.dir / "pwned").exists())
        self.assertFalse(Path("pwned").exists())


if __name__ == "__main__":
    unittest.main()
