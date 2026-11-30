"""macOS USB / Plug-and-Play helpers (stdlib + optional PyUSB).

This is the macOS counterpart of ``winpnp.py``: it answers the questions the
launcher asks (is the goggles present, in which mode, what does the Mac see on
USB right now) with the same API, so ``shramko_goggles_link.py`` can use either
module without a second code path.

Unlike Windows there is no driver to install: libusb-1.0 on macOS talks to the
USB device through IOKit directly. What a user *can* need is Screen Recording
permission for the terminal / app (for the capturer) and, on some setups, an
unblocked Terminal with access to USB devices. ``NoDriver`` from goggles_usb is
therefore reported with a different hint here.

Device inventory comes from ``system_profiler SPUSBDataType -json`` (always
available, no extra package). Interface numbers, which distinguish stock mode
(MI_04 = DUML, class ff/43/01) from service mode (MI_02 = ADB, class ff/42/01),
are read with PyUSB when it is installed. Names of goggles seen before are kept
in a small JSON file under Application Support, because macOS does not expose
a PnP history like Windows does.

Part of Shramko Goggles Link (AGPL-3.0-or-later).
"""
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from goggles_usb import libusb_backend  # same backend discovery as the launcher's USB link

VIDPID = '2CA3:0020'
VID = 0x2CA3
PID = 0x0020

APP_SUPPORT = Path.home() / 'Library' / 'Application Support' / 'ShramkoGogglesLink'
SEEN_FILE = APP_SUPPORT / 'seen-goggles.json'

# DJI products that share the goggles' USB id and are certainly not goggles.
_NOT_GOGGLES = ('avata', 'mavic', 'mini', 'air', 'neo', 'flip', 'inspire', 'matrice', 'phantom', 'rc',
                'osmo', 'action', 'pocket', 'mic', 'ronin', 'o3', 'o4')
_DJI_ASSISTANT = ('dji assistant', 'djiservice', 'dji assistant 2')


def usb_kind(bus_name):
    """'goggles', 'other' or 'unknown' from the USB product name."""
    low = (bus_name or '').strip().lower()
    if 'goggle' in low:
        return 'goggles'
    # system_profiler names DJI products "DJI Avata 2", "DJI Mavic 3", ...
    for prefix in ('dji ', 'dji-'):
        if low.startswith(prefix):
            low = low[len(prefix):]
            break
    if low.startswith(_NOT_GOGGLES):
        return 'other'
    return 'unknown'


def _is_goggles_name(bus_name):
    return usb_kind(bus_name) == 'goggles'


def _hex(value):
    """system_profiler prints vendor ids as '0x2ca3' or as an int."""
    if value is None:
        return None
    if isinstance(value, int):
        return value
    try:
        return int(str(value).strip(), 16)
    except ValueError:
        return None


def _profiler_devices(json_text):
    """Flatten system_profiler's nested bus tree into device dicts."""
    try:
        data = json.loads(json_text or '{}')
    except (ValueError, TypeError):
        return []
    out = []

    def walk(item, bus):
        if isinstance(item, list):
            for x in item:
                walk(x, bus)
            return
        if not isinstance(item, dict):
            return
        name = item.get('_name') or ''
        here = bus or name
        vid, pid = _hex(item.get('vendor_id')), _hex(item.get('product_id'))
        if vid is not None:
            out.append(dict(id='%04X:%04X@%s' % (vid, pid or 0, item.get('location_id') or here),
                            vid=vid, pid=pid, mi=None, service='libusb', cls='', name=name,
                            bus_name=name, problem=0, parent=here,
                            serial=item.get('serial_number') or ''))
        child_keys = ('devices', 'media', '_items', 'disks', 'buses')
        for key in child_keys:
            if key in item:
                walk(item[key], here)
        # system_profiler sometimes nests children under arbitrary keys
        for key, value in item.items():
            if (key.startswith('_') or key in child_keys or
                    key in ('vendor_id', 'product_id', 'serial_number', 'location_id')):
                continue
            if isinstance(value, (list, dict)) and any(
                    isinstance(x, dict) and 'vendor_id' in x for x in (value if isinstance(value, list) else [value])):
                walk(value, here)

    walk(data.get('SPUSBDataType', []), '')
    return out


def _profiler():
    try:
        r = subprocess.run(['system_profiler', 'SPUSBDataType', '-json'], capture_output=True, text=True,
                           timeout=30)
        if r.returncode == 0 and r.stdout:
            return _profiler_devices(r.stdout)
    except (OSError, subprocess.TimeoutExpired):
        pass
    return []


def _pyusb_interfaces():
    """[(mi, class/subclass/protocol, location)] for DJI devices; requires PyUSB."""
    try:
        import usb.core
        import usb.util
    except ImportError:
        return []
    out = []
    try:
        devices = list(usb.core.find(find_all=True, idVendor=VID, idProduct=PID,
                                     backend=libusb_backend()) or [])
    except Exception:  # noqa: BLE001 - no backend / permission problem: profiler still works
        return []
    for dev in devices:
        loc = '%s:%s' % (getattr(dev, 'bus', 0), getattr(dev, 'address', 0))
        try:
            for intf in dev.get_active_configuration():
                out.append((int(intf.bInterfaceNumber),
                            '%02X/%02X/%02X' % (intf.bInterfaceClass, intf.bInterfaceSubClass,
                                                intf.bInterfaceProtocol),
                            loc))
        except Exception:  # noqa: BLE001
            pass
    return out


def _remember(names):
    try:
        APP_SUPPORT.mkdir(parents=True, exist_ok=True)
        old = []
        if SEEN_FILE.is_file():
            old = json.loads(SEEN_FILE.read_text(encoding='utf-8'))
        for n in names:
            if n not in old:
                old.append(n)
        SEEN_FILE.write_text(json.dumps(old[-20:]), encoding='utf-8')
    except (OSError, ValueError):
        pass


def usb_nodes(present=True):
    """USB nodes in the shape winpnp.usb_nodes() returns.

    [{'id', 'vid', 'pid', 'mi', 'service', 'cls', 'name', 'bus_name', 'problem', 'parent'}]
    'mi' is the interface number or None for the whole device. 'service' is
    'libusb' on macOS: there is no per-interface driver to bind.
    """
    nodes = _profiler()
    if not nodes:
        # Fallback when system_profiler is unavailable (rare, e.g. a stripped environment).
        try:
            import usb.core
            for dev in (usb.core.find(find_all=True, backend=libusb_backend()) or []):
                vid, pid = int(dev.idVendor), int(dev.idProduct)
                nodes.append(dict(id='%04X:%04X@%s:%s' % (vid, pid, getattr(dev, 'bus', 0),
                                                          getattr(dev, 'address', 0)),
                                  vid=vid, pid=pid, mi=None, service='libusb', cls='',
                                  name='USB device %04X:%04X' % (vid, pid),
                                  bus_name='', problem=0, parent='', serial=''))
        except Exception:  # noqa: BLE001
            return []
    ifaces = _pyusb_interfaces()
    for n in list(nodes):
        if n['vid'] != VID or n['pid'] != PID:
            continue
        for mi, cls, _loc in ifaces:
            child = dict(n)
            child.update(mi=mi, cls=cls, service='libusb',
                         parent=n['id'], id='%s#MI_%02X' % (n['id'], mi))
            nodes.append(child)
    return nodes


def list_goggles(nodes=None):
    """Present nodes of the goggles (whole device + per-interface children)."""
    if nodes is None:
        nodes = usb_nodes()
    groups = {}
    for n in nodes:
        if n['vid'] == VID and n['pid'] == PID:
            key = n['parent'] if n['mi'] is not None else n['id']
            groups.setdefault(key, []).append(n)
    for want in ('goggles', 'unknown'):
        for group in groups.values():
            head = next((n for n in group if n['mi'] is None), None)
            if head and usb_kind(head.get('bus_name')) == want:
                _remember([head['bus_name'].split('-')[0]])
                return group
    return []


def goggles_name(nodes):
    for n in nodes or []:
        if n['mi'] is None and n.get('bus_name'):
            return n['bus_name'].split('-')[0]
    return ''


def usb_devices(nodes=None):
    """Whole, non-hub USB devices: {location id: node}."""
    if nodes is None:
        nodes = usb_nodes()
    out = {}
    for n in nodes:
        if n['mi'] is None:
            out[n['id']] = n
    return out


def usb_failed(node):
    name = (node.get('name') or '').lower()
    return node.get('problem', 0) or 'unknown usb device' in name or not name


def usb_label(node):
    dji = node.get('vid') == VID
    bus = node.get('bus_name') or ''
    name = (bus.split('-')[0] if dji else bus) or node.get('name') or 'unnamed device'
    if node.get('vid') is None:
        return name
    return '%s (%sUSB id %04X:%04X)' % (name, 'DJI, ' if dji else '', node['vid'], node.get('pid') or 0)


def other_dji(nodes=None):
    if nodes is None:
        nodes = usb_nodes()
    mine = {n['id'] for n in list_goggles(nodes)}
    return [n for n in usb_devices(nodes).values()
            if n['vid'] == VID and n['id'] not in mine]


def known_goggles():
    """Names of goggles seen on this Mac before (kept in Application Support)."""
    try:
        if SEEN_FILE.is_file():
            old = json.loads(SEEN_FILE.read_text(encoding='utf-8'))
            if isinstance(old, list):
                return [n for n in old if isinstance(n, str)]
    except (OSError, ValueError):
        pass
    return [goggles_name(list_goggles())] if goggles_name(list_goggles()) else []


def describe(nodes):
    lines = []
    for n in sorted(nodes or [], key=lambda x: (x['mi'] is None, x['mi'] or 0)):
        lines.append('  %-8s driver=%-10s class=%-10s %s' % (
            'parent' if n['mi'] is None else 'MI_%02X' % n['mi'], n.get('service') or '(none)',
            n.get('cls') or '-', n.get('bus_name') or n.get('name') or ''))
    return '\n'.join(lines)


def mode(nodes):
    """'absent' | 'adb' | 'stock' from the USB interfaces.

    Stock goggles expose MI_04 with class ff/43/01 (DUML bulk). Service mode
    re-enumerates with MI_02, class ff/42/01 (ADB); the serial interface MI_00
    is also present then.
    """
    if not nodes:
        return 'absent'
    intfs = [n for n in nodes if n['mi'] is not None]
    if any(n.get('cls') == 'FF/42/01' for n in intfs):
        return 'adb'
    if any(n.get('cls') == 'FF/43/01' for n in intfs):
        return 'stock'
    mis = {n['mi'] for n in intfs}
    if mis & {3, 4, 5, 6, 7}:
        return 'stock'
    if mis and mis <= {0, 1, 2}:
        return 'adb'
    return 'stock'


def is_admin():
    return hasattr(os, 'geteuid') and os.geteuid() == 0


def dji_assistant_processes():
    """[(pid, name, path)] of running DJI Assistant programs."""
    out = []
    try:
        r = subprocess.run(['ps', '-axo', 'pid=,comm='], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return out
    for line in (r.stdout or '').splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) != 2:
            continue
        try:
            pid = int(parts[0])
        except ValueError:
            continue
        name = parts[1]
        if any(s in name.lower() for s in _DJI_ASSISTANT):
            out.append((pid, name, name))
    return out


def close_dji_assistant(log=print):
    """Ask DJI Assistant to quit so it releases the goggles. Returns (closed, left)."""
    procs = dji_assistant_processes()
    for pid, name, _path in procs:
        try:
            os.kill(pid, signal.SIGTERM)
            log('ended %s (pid %d)' % (name, pid))
        except OSError:
            pass
    time.sleep(1.5)
    return len(procs), len(dji_assistant_processes())


def display_adapters():
    names = []
    try:
        r = subprocess.run(['system_profiler', 'SPDisplaysDataType'], capture_output=True, text=True,
                           timeout=20)
        for line in (r.stdout or '').splitlines():
            line = line.strip()
            for key in ('Chipset Model:', 'Vendor:'):
                if line.startswith(key):
                    value = line[len(key):].strip()
                    if value and value not in names:
                        names.append(value)
    except (OSError, subprocess.TimeoutExpired):
        pass
    return names


def _processes():
    """[(pid, name)] for the bundled-adb cleanup in the launcher."""
    out = []
    try:
        r = subprocess.run(['ps', '-axo', 'pid=,comm='], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return out
    for line in (r.stdout or '').splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) == 2:
            try:
                out.append((int(parts[0]), os.path.basename(parts[1])))
            except ValueError:
                pass
    return out


def _process_path(pid):
    try:
        r = subprocess.run(['lsof', '-p', str(pid), '-Fn'], capture_output=True, text=True, timeout=10)
        for line in (r.stdout or '').splitlines():
            if line.startswith('n/'):
                return line[2:]
    except (OSError, subprocess.TimeoutExpired):
        pass
    return ''


if __name__ == '__main__':
    everything = usb_nodes()
    nodes = list_goggles(everything)
    print('mode:', mode(nodes), '| name:', goggles_name(nodes) or '-')
    print(describe(nodes))
    print('other DJI devices:', [usb_label(n) for n in other_dji(everything)] or 'none')
    print('goggles seen before:', ', '.join(known_goggles()) or 'none')
    print('USB devices now:')
    for n in usb_devices(everything).values():
        print('  ' + usb_label(n))
