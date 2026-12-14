"""libvirt side of the extension: list VMs, build the commands that act on them.

Kept free of Ulauncher imports so it can be tested on its own.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import Callable, Iterable

DEFAULT_URIS = ("qemu:///system", "qemu:///session")
DEFAULT_NETWORK = "default"
REQUIRED_TOOLS = ("virsh", "virt-manager")
APP_NAME = "libvirt VMs"

# The states `virsh list` prints. Matched at the end of a row, so names with
# spaces parse correctly.
_STATES = ("running", "idle", "paused", "in shutdown", "shut off", "crashed", "pmsuspended", "dying", "blocked")
_ROW = re.compile(r"^\s*(?P<id>\S+)\s+(?P<name>.+?)\s+(?P<state>" + "|".join(map(re.escape, _STATES)) + r")\s*$")

# Runs detached from Ulauncher. Arguments: action, uri, name, network.
# A user-session URI has no libvirt networks to start; for the others the
# network (if any) is started first, as virt-manager would. Errors become a
# desktop notification, since no terminal is attached.
_SCRIPT = r"""
set -u
action=$1 uri=$2 name=$3 net=$4
v() { virsh --connect "$uri" "$@"; }
fail() {
  if command -v notify-send >/dev/null; then
    notify-send -a "$APP_NAME" "$name" "$1"
  fi
  exit 1
}
if [ "$action" = shutdown ]; then
  out=$(v shutdown "$name" 2>&1) || fail "$out"
  exit 0
fi
case $uri in
  */session) ;;
  *)
    if [ -n "$net" ] && ! v net-list --name | grep -qxF -- "$net"; then
      out=$(v net-start "$net" 2>&1) || fail "$out"
    fi
    ;;
esac
if ! v domstate "$name" | grep -qx running; then
  out=$(v start "$name" 2>&1) || fail "$out"
fi
if [ "$action" = console ]; then
  exec virt-manager --connect="$uri" --show-domain-console "$name"
fi
"""

Runner = Callable[..., subprocess.CompletedProcess]


@dataclass(frozen=True)
class Vm:
    name: str
    state: str
    uri: str

    @property
    def running(self) -> bool:
        return self.state == "running"

    @property
    def session(self) -> bool:
        return self.uri.endswith("/session")

    @property
    def label(self) -> str:
        return f"{self.state}, session" if self.session else self.state

    @property
    def actions(self) -> dict[str, str]:
        """Action id -> display name. The first is what Enter does."""
        if self.running:
            return {"console": "Open console", "shutdown": "Shut down"}
        if self.state == "shut off":
            return {"console": "Start and open console", "start": "Start"}
        return {"console": "Open console"}


def parse_list(output: str, uri: str) -> list[Vm]:
    """Parse `virsh list --all` (a header, a rule, then Id/Name/State rows)."""
    vms = []
    for line in output.splitlines()[2:]:
        if m := _ROW.match(line):
            vms.append(Vm(m["name"], m["state"], uri))
    return vms


def list_vms(uris: Iterable[str], run: Runner = subprocess.run) -> list[Vm]:
    """All VMs on the given connections, running ones first, then by name.
    A connection that can't be reached is skipped."""
    vms: list[Vm] = []
    for uri in uris:
        try:
            proc = run(
                ["virsh", "--connect", uri, "list", "--all"],
                capture_output=True,
                text=True,
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if proc.returncode == 0:
            vms.extend(parse_list(proc.stdout, uri))
    return sorted(vms, key=lambda v: (not v.running, v.name.casefold(), v.uri))


def matches(vm: Vm, query: str) -> bool:
    """True when every word of the query is in the VM's name or label."""
    haystack = f"{vm.name} {vm.label}".casefold()
    return all(word in haystack for word in query.casefold().split())


def missing_tools() -> list[str]:
    return [tool for tool in REQUIRED_TOOLS if shutil.which(tool) is None]


def action_argv(action: str, vm: Vm, network: str) -> list[str]:
    """The command for an action: console, start or shutdown."""
    if action not in ("console", "start", "shutdown"):
        msg = f"unknown action: {action}"
        raise ValueError(msg)
    script = _SCRIPT.replace("$APP_NAME", APP_NAME)
    return ["bash", "-c", script, "libvirt-vm", action, vm.uri, vm.name, network]


def spawn(argv: list[str]) -> None:
    """Start a command detached from Ulauncher, so closing it doesn't stop the command."""
    subprocess.Popen(
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
