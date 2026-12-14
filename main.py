"""Ulauncher extension: list libvirt VMs, start one and open its console."""

from __future__ import annotations

from typing import Any

import libvirt_vms as lv
from ulauncher.api import Extension, Result, effects

ICON = "images/icon.svg"


class LibvirtExtension(Extension):
    def _uris(self) -> list[str]:
        return str(self.preferences.get("uris") or "").split() or list(lv.DEFAULT_URIS)

    def _network(self) -> str:
        return str(self.preferences.get("network", lv.DEFAULT_NETWORK)).strip()

    def on_input(self, query_str: str, _trigger_id: str) -> list[Result]:
        if missing := lv.missing_tools():
            return [notice("libvirt tools are missing", "Install " + ", ".join(missing))]
        uris = self._uris()
        vms = [vm for vm in lv.list_vms(uris) if lv.matches(vm, query_str)]
        if not vms:
            title = "No matching VMs" if query_str.strip() else "No VMs"
            return [notice(title, " ".join(uris))]
        return [vm_result(vm) for vm in vms]

    def on_result_activation(self, action_id: str, result: Result) -> Any:
        vm = lv.Vm(result["vm_name"], result["vm_state"], result["vm_uri"])
        lv.spawn(lv.action_argv(action_id, vm, self._network()))
        return effects.close_window()


def vm_result(vm: lv.Vm) -> Result:
    # vm_* travel with the result; the extension gets this object back on activation.
    return Result(
        name=vm.name,
        description=vm.label,
        icon=ICON,
        actions={action_id: {"name": name} for action_id, name in vm.actions.items()},
        vm_name=vm.name,
        vm_state=vm.state,
        vm_uri=vm.uri,
    )


def notice(name: str, description: str) -> Result:
    """A result with no actions: Enter does nothing."""
    return Result(name=name, description=description, icon=ICON)


if __name__ == "__main__":
    LibvirtExtension().run()
