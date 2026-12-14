# ulauncher-libvirt

A [Ulauncher](https://ulauncher.io) 6 extension for libvirt VMs. Type `vm`
to list the VMs on each connection (by default `qemu:///system`, the one
virt-manager uses, and `qemu:///session`), running ones first.

- **Enter** starts the VM if it's off and opens its virt-manager console.
  For a VM on a system connection, the `default` network is started first
  if it isn't running.
- **Alt+Enter** shows the other actions: **Start** (no console) for a VM
  that's off, **Shut down** (an ACPI shutdown, as `virsh shutdown`) for a
  running one.
- More words after `vm` narrow the list: every word must appear in the
  name or the state (`vm win test`, `vm running`, `vm session`).

Errors (a VM that won't start, a missing network) show as a desktop
notification.

Needs Ulauncher 6 (extension API 3), `virsh` (libvirt-clients) and
virt-manager. Python standard library only.

## Preferences

| Preference | Default | |
|---|---|---|
| Keyword | `vm` | |
| Connections | `qemu:///system qemu:///session` | libvirt URIs, separated by spaces |
| Network | `default` | Started before a VM on any connection but a `.../session` one; empty for none |

## Install

In Ulauncher's preferences, Extensions > Add extension, paste
`https://github.com/shadkaske/ulauncher-libvirt`. Or clone it into
`~/.local/share/ulauncher/extensions/` and restart Ulauncher.

## Tests

```sh
python3 -m unittest discover -s tests -v
```

`tests/test_libvirt_vms.py` runs everywhere: the action script runs against
stub `virsh`, `virt-manager` and `notify-send`. `tests/test_extension.py`
drives `main.py` through Ulauncher's real API and is skipped unless that
imports: install Ulauncher 6, or set `ULAUNCHER_SRC` to an unpacked
Ulauncher 6 source tree.
