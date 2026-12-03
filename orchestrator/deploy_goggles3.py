"""Deploy the Eyepiece receiver to a rooted DJI Goggles 3 and stream the PC screen.

Assumes ADB root is already enabled (see goggles_usb.enable()). Ports toolya's
natartos install flow (grom-labs/toolya cli/src/natartos.rs, selinux.rs, AGPL-3.0):
SELinux permissive via devmem, remount /vendor rw, push loader + mods + bridge,
enable mods, inject the loader into dji_glasses, start the bridge, adb forward.

Then runs ../eyepiece-pc/eyepiece_pc.py so the monitor appears in the goggles.

Verified live 2026-11-28 on DJI Goggles 3 fw 01.00.1400: ~100 fps, head tracking.
"""
import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
# In the dev tree, put the orchestrator and sender dirs on sys.path so the
# imports below (and in-process eyepiece_pc) resolve. Frozen builds find these
# as bundled top-level modules regardless of sys.path.
for _p in (str(HERE), str(REPO / 'eyepiece-pc')):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from _paths import resource_path, bundled_exe  # noqa: E402

DIST = Path(resource_path('goggles-mods/dist'))
SENDER = REPO / 'eyepiece-pc' / 'eyepiece_pc.py'  # dev reference; frozen calls run() in-process

# SELinux selinux_state addresses per kernel build (toolya contract); enforce +1.
SELINUX_ADDRS = ['0x17b6648', '0x17e6888']
SELINUX_ENFORCING = 0x01000100
SELINUX_PERMISSIVE = 0x01000000
GOGGLES3_PRODUCT = 'e3t_zv902'
EP_PORT = 42420
MODS = ['hook_overlay.so', 'hook_menu.so', 'mod_zuim_eyepiece.so']
BRIDGE_REMOTE = '/vendor/natartos/apps/eyepiece/eyepiece_bridge'

TMP = '/data/local/tmp'
# The address deploy made permissive, so --uninstall can put it back even in a new run.
SELINUX_RESTORE = TMP + '/natartos_selinux.restore'
INJECT_PID = TMP + '/natartos_inject.pid'
WD_STATE = TMP + '/natartos_watchdog.state'
WD_STOP = TMP + '/natartos_watchdog.stop'
# Everything this receiver writes in /data/local/tmp. natartos_selinux.restore is removed last,
# by restore_enforcing(), after the one write that puts SELinux back.
OUR_TMP_FILES = ['eyepiece.lock', 'eyepiece.log', 'eyepiece_fb.log', 'fb_shared', 'fb_stop',
                 'fb_override', 'fb_write.bin', 'natartos.log', 'natartos_inject.log',
                 'natartos_inject.pid', 'natartos_restart', 'screencap.bin', 'screencap.log',
                 'natartos_watchdog.pid', 'natartos_watchdog.log', 'natartos_watchdog.state',
                 'natartos_watchdog.restore', 'natartos_watchdog.stop', 'natartos_watchdog.alive',
                 'natartos_watchdog.sh', 'natartos_selinux.restore']
# The loader keeps its own state directly under /data. These are not in /data/local/tmp.
OUR_DATA_FILES = ['.natartos_bootcount', '.natartos_disabled', '.natartos_status']
RECOVERY = """\
To bring the goggles back, in this order:
  1. Power-cycle the goggles (hold the power button, switch off, switch on).
  2. Run this starter again with --uninstall.
  3. Reflash the goggles firmware with DJI Assistant 2.
  4. Contact DJI support."""
UNINSTALL_DONE = """\
Uninstall finished: the receiver files were removed from the goggles.
Switch the goggles off and on now: service mode and root last until power-off.
The Mac itself needs no driver change, so there is nothing to undo here."""


class SelinuxWriteMismatch(RuntimeError):
    """The one SELinux byte did not read back; no further write is made."""


NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
# No mDNS discovery: without it adb opens no network socket, so no firewall prompt on either OS.
ADB_ENV = dict(os.environ, ADB_MDNS='0')


def find_adb(explicit=None):
    candidates = [explicit, os.environ.get('SHRAMKO_ADB'),
                  bundled_exe('adb.exe' if sys.platform == 'win32' else 'adb')]
    if sys.platform == 'darwin':
        candidates += ['/opt/homebrew/bin/adb', '/usr/local/bin/adb',
                       os.path.expanduser('~/Library/Android/sdk/platform-tools/adb'),
                       os.path.expanduser('~/.local/bin/adb'),
                       os.path.expanduser('~/.local/share/android/platform-tools/adb')]
    else:
        candidates += [r'C:\dev\_tools\platform-tools\adb.exe']
    for c in candidates + ['adb']:
        if not c:
            continue
        try:
            subprocess.run([c, 'version'], capture_output=True, check=True, env=ADB_ENV, creationflags=NO_WINDOW)
            return c
        except (OSError, subprocess.CalledProcessError):
            continue
    raise SystemExit('adb not found; set SHRAMKO_ADB or install platform-tools')


class Adb:
    """adb pinned to the goggles, so a phone with USB debugging on the same PC does not confuse it."""

    def __init__(self, adb, serial=None):
        self.adb = adb
        self.serial = serial

    def _run(self, args, timeout=60, targeted=True):
        cmd = [self.adb] + (['-s', self.serial] if targeted and self.serial else []) + list(args)
        try:
            return subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace',
                                  timeout=timeout, env=ADB_ENV, creationflags=NO_WINDOW)
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(cmd, 124, '', 'adb timed out after %d s' % timeout)

    def shell(self, cmd, check=False, timeout=60):
        r = self._run(['shell', cmd], timeout=timeout)
        if check and r.returncode:
            raise RuntimeError('adb shell failed: %s\n%s' % (cmd, r.stderr))
        return (r.stdout or '') + (r.stderr or '')

    def push(self, local, remote):
        # local must be a native local path; remote stays literal
        r = self._run(['push', str(local), remote], timeout=120)
        if r.returncode:
            raise RuntimeError('push %s -> %s failed: %s' % (local, remote, r.stderr))

    def forward(self, port):
        r = self._run(['forward', 'tcp:%d' % port, 'tcp:%d' % port])
        if r.returncode:
            raise RuntimeError('adb forward failed: %s' % (r.stderr or r.stdout))

    def devices(self):
        """[(serial, state, description)] as adb sees them now."""
        out = self._run(['devices', '-l'], timeout=30, targeted=False).stdout or ''
        rows = []
        for ln in out.splitlines()[1:]:
            parts = ln.split()
            if len(parts) >= 2:
                rows.append((parts[0], parts[1], ' '.join(parts[2:])))
        return rows

    def find_goggles(self):
        """Serial of the goggles in service mode, or None. Remembers it for the next commands."""
        ready = [(s, d) for s, st, d in self.devices() if st == 'device']
        for s, d in ready:
            low = d.lower()
            if 'zv90' in low or 'e3t' in low or 'dji' in low:
                self.serial = s
                return s
        for s, _d in ready:       # description did not say: ask the device itself
            r = subprocess.run([self.adb, '-s', s, 'shell', 'pidof dji_glasses'], capture_output=True, text=True,
                               env=ADB_ENV, creationflags=NO_WINDOW)
            if (r.stdout or '').strip():
                self.serial = s
                return s
        return None

    def online(self):
        return bool(self.find_goggles())

    def exec_out(self, cmd, timeout=120):
        """Raw bytes of a shell command's output (adb exec-out does no line-ending translation)."""
        full = [self.adb] + (['-s', self.serial] if self.serial else []) + ['exec-out', cmd]
        try:
            return subprocess.run(full, capture_output=True, timeout=timeout, env=ADB_ENV,
                                  creationflags=NO_WINDOW).stdout or b''
        except subprocess.TimeoutExpired:
            return b''

    def kill_server(self):
        self._run(['kill-server'], timeout=20, targeted=False)


def _selinux_is_permissive(adb):
    out = adb.shell('getenforce 2>/dev/null; cat /sys/fs/selinux/enforce 2>/dev/null')
    return 'permissive' in out.lower() or out.strip().endswith('0')


def find_selinux_state(adb):
    """Physical address of the kernel's selinux_state, found by its shape. None unless exactly one fits.

    For firmware whose address is not in SELINUX_ADDRS. Read-only: the kernel data area named in
    /proc/iomem is copied out and searched for the one place that looks like
        bool disabled=0, enforcing, checkreqprot, initialized=1, policycap[...], (padding), *avc, *ss
    with two distinct kernel pointers. On fw 01.00.1400 this finds 0x17b6648 and nothing else
    (checked 2026-11-29), the same address the table has.
    """
    import re
    import struct
    m = re.search(r'([0-9a-fA-F]+)-([0-9a-fA-F]+)\s*:\s*Kernel data', adb.shell('cat /proc/iomem'))
    if m:
        start = int(m.group(1), 16) & ~0xFFF
        end = (int(m.group(2), 16) + 0x1000) & ~0xFFF
    else:
        # While SELinux is still enforcing /proc/iomem is not readable (seen live 2026-11-29), so
        # take the low memory where this chip's kernel image sits. The read may stop early at a
        # reserved area; what was read before that is still searched.
        start, end = 0x00080000, 0x02000000
    if not 0 < end - start <= (64 << 20) or start == 0:
        return None
    data = adb.exec_out('busybox dd if=/dev/mem bs=4096 skip=%d count=%d 2>/dev/null'
                        % (start // 4096, (end - start) // 4096))
    if len(data) < (4 << 20):
        return None

    def kernel_pointer(v):
        return (v >> 48) == 0xFFFF and (v & 7) == 0 and v < 0xFFFFFFFFFFFFF000

    found = []
    for off in range(0, len(data) - 64, 4):
        b = data[off:off + 4]
        if b[0] != 0 or b[1] != 1 or b[2] not in (0, 1) or b[3] != 1:      # enforcing=1, initialized=1
            continue
        for ncap in range(4, 13):
            if any(c not in (0, 1) for c in data[off + 4:off + 4 + ncap]):
                break
            p = (off + 4 + ncap + 7) & ~7
            if any(data[off + 4 + ncap:p]):
                continue
            avc, ss = struct.unpack_from('<QQ', data, p)
            if kernel_pointer(avc) and kernel_pointer(ss) and avc != ss:
                found.append(start + off)
                break
    return found[0] if len(found) == 1 else None


def _devmem_read(adb, addr, width=32):
    """Value read by busybox devmem at a physical address, or None. Read-only."""
    out = adb.shell('busybox devmem 0x%X %d 2>/dev/null' % (addr, width)).strip()
    try:
        return int(out.split()[-1], 16)
    except (IndexError, ValueError):
        return None


def _hex(v, width=0):
    return 'unreadable' if v is None else '0x%0*X' % (width, v)


def _selinux_address(adb):
    """Address of selinux_state: a known build first, else the structural search. Read-only."""
    for text in SELINUX_ADDRS:
        addr = int(text, 16)
        if _devmem_read(adb, addr, 32) in (SELINUX_ENFORCING, SELINUX_PERMISSIVE):
            return addr
    return find_selinux_state(adb)


def _write_selinux_restore(adb, addr):
    """Remember the address deploy switched, so --uninstall can put enforcing back later."""
    adb.shell('echo "0x%X 0x%X 0x%08X" > %s'
              % (addr, addr + 1, SELINUX_PERMISSIVE, SELINUX_RESTORE))


def _selinux_write_address(adb, log=print):
    """(address, word) of the live selinux_state for a write, or (None, None) after a refusal.

    Read-only: known builds first, else the structural search. A permissive word while getenforce
    says enforcing is not trusted (stale bytes or cache lag), so nothing is written there.
    """
    permissive_seen = None
    for text in SELINUX_ADDRS:
        addr = int(text, 16)
        word = _devmem_read(adb, addr, 32)
        if word == SELINUX_ENFORCING:
            return addr, word
        if word == SELINUX_PERMISSIVE:
            permissive_seen = addr
    if permissive_seen is not None:
        log('SELinux report (nothing written): address=%s reads permissive while getenforce says enforcing'
            % _hex(permissive_seen))
        return None, None
    addr = find_selinux_state(adb)
    if addr is None:
        log('      no known SELinux address fits this firmware and the search found no single match')
        return None, None
    log('      SELinux state located by search at 0x%X' % addr)
    return addr, _devmem_read(adb, addr, 32)


def selinux_permissive(adb, wait_s=30.0, log=print):
    """Clear selinux_state.enforcing through /dev/mem, then wait until the kernel sees it.

    The write goes through an uncached /dev/mem mapping while the kernel reads its own cached copy,
    so getenforce can still say Enforcing right after a successful write. Seen live 2026-11-29 on a
    freshly booted Goggles 3: the old one-shot check failed although the byte was already 0, and the
    goggles reported Permissive minutes later. So: check first, read the 4 bytes, write exactly one
    byte, read the byte back, then poll, touching a few MB of memory between polls so the stale
    cache line gets evicted.

    A read-back mismatch raises SelinuxWriteMismatch and removes the restore file: no second write
    is made. The address comes from the table of known firmware builds; when none of them holds the
    expected bytes (another firmware), it is located by find_selinux_state().
    """
    if _selinux_is_permissive(adb):
        # Left permissive by an earlier run (killed, cable pulled) or this is a second start
        # without a power cycle. Remember where the state is, so --uninstall can restore it.
        if not adb.shell('cat %s 2>/dev/null' % SELINUX_RESTORE).strip():
            addr = _selinux_address(adb)
            if addr is not None:
                _write_selinux_restore(adb, addr)
        return True
    addr, word = _selinux_write_address(adb, log=log)
    if addr is None:
        return False
    if word != SELINUX_ENFORCING:
        log('SELinux report (nothing written): address=%s, read=%s, expected the enforcing value'
            % (_hex(addr), _hex(word, 8)))
        return False
    log('      SELinux state at %s: one byte write' % _hex(addr))
    _write_selinux_restore(adb, addr)       # owed from just before the write
    adb.shell('busybox devmem 0x%X 8 0x00' % (addr + 1))
    back = _devmem_read(adb, addr + 1, 8)
    if back != 0:
        adb.shell('rm -f %s' % SELINUX_RESTORE)
        log('SELinux report (read-back mismatch): address=%s, read_back=%s; no second write.'
            % (_hex(addr), _hex(back, 2)))
        log(RECOVERY)
        raise SelinuxWriteMismatch('the SELinux byte did not read back as 0 after the write; '
                                   'no second write is made. Power the goggles off and on.')
    t0 = time.time()
    while time.time() - t0 < wait_s:
        if _selinux_is_permissive(adb):
            log('      permissive after %.1f s' % (time.time() - t0))
            return True
        adb.shell('busybox dd if=/dev/zero of=/dev/null bs=4M count=8 2>/dev/null')
        time.sleep(0.5)
    log('      SELinux byte is 0 but the kernel still reports enforcing; power the goggles off and on.')
    return False


def deploy(adb, log=print):
    # Device-safety gates before the first write: wrong model or a verified /vendor is refused.
    model_gate(adb)
    vendor_gate(adb, log=log)
    log('[1/6] SELinux permissive...')
    if not selinux_permissive(adb, log=log):
        _cleanup_failed_deploy(adb, log=log)
        raise SystemExit('this goggles firmware is not supported yet (its protection could not be '
                         'switched to permissive)')
    try:
        log('[2/6] remount /vendor rw + dirs...')
        adb.shell('mount -o remount,rw /vendor')
        try:
            adb.shell('mkdir -p /vendor/natartos/mods /vendor/natartos/enabled '
                      '/vendor/natartos/apps/eyepiece /data/local/tmp; chmod 777 /data/local/tmp')
            log('[3/6] push loader + mods + bridge + inject...')
            adb.push(DIST / 'natartos_loader.so', '/vendor/natartos/natartos_loader.so')
            for m in MODS:
                adb.push(DIST / m, '/vendor/natartos/mods/' + m)
            adb.push(DIST / 'eyepiece_bridge', BRIDGE_REMOTE)
            adb.push(DIST / 'inject.sh', '/vendor/natartos/inject.sh')
            adb.shell('chmod 644 /vendor/natartos/natartos_loader.so /vendor/natartos/mods/*.so; '
                      'chmod 755 %s /vendor/natartos/inject.sh' % BRIDGE_REMOTE)
            log('[4/6] enable mods...')
            adb.shell('for m in %s; do touch /vendor/natartos/enabled/$m; done; sync' % ' '.join(MODS))
        finally:
            # Also on a failed push, Ctrl+C or a pulled cable: never leave /vendor writable.
            vendor_readonly(adb, log=log)
        log('[5/6] inject loader into dji_glasses...')
        adb.shell('busybox pkill -9 eyepiece_bridge 2>/dev/null; '
                  'rm -f /data/local/tmp/natartos_inject.log /data/local/tmp/fb_stop /data/local/tmp/fb_override; '
                  'setsid sh /vendor/natartos/inject.sh </dev/null >/dev/null 2>&1 &')
        for _ in range(12):
            time.sleep(1)
            env = adb.shell('P=$(pidof dji_glasses); tr "\\0" "\\n" < /proc/$P/environ 2>/dev/null | grep LD_PRELOAD')
            if 'natartos_loader.so' in env:
                log('      dji_glasses up with loader')
                break
        else:
            raise SystemExit('dji_glasses did not come up with the loader')
        log('[6/6] start bridge + forward...')
        adb.shell('rm -f /data/local/tmp/eyepiece.lock /data/local/tmp/eyepiece.log; '
                  'setsid sh -c "exec %s -l /data/local/tmp/eyepiece.log" </dev/null >/dev/null 2>&1 &'
                  % BRIDGE_REMOTE)
        time.sleep(3)
        listening = '0100007F:A5B4' in adb.shell('cat /proc/net/tcp')
        if not listening:
            raise SystemExit('bridge not listening on %d; see adb shell cat /data/local/tmp/eyepiece.log'
                             % EP_PORT)
        adb.forward(EP_PORT)
        log('      bridge listening on %d, port forwarded' % EP_PORT)
    except BaseException:
        # Stop the receiver, bring the stock screen back, /vendor ro and SELinux enforcing.
        _cleanup_failed_deploy(adb, log=log)
        raise


# -- uninstall (ported from Shramko Goggles Link 1.3.0) ----------------------------------------
# The Windows uninstaller uses a watchdog on the goggles. This macOS port never installs that
# watchdog, so it does the same stop itself: receiver and inject loop end, the goggles' own
# dji_glasses comes back, /vendor/natartos and our /data/local/tmp files go, /vendor is set
# read-only again, and SELinux is put back to enforcing with one guarded write.

UI_STATE = ('echo svc=$(getprop init.svc.dji_glasses); for p in $(pidof sh); do [ "$p" != "$$" ] && '
            'case "$(cat /proc/$p/cmdline 2>/dev/null)" in *natartos/injec[t].sh*) echo loop=$p;; esac; done; '
            'for p in $(pidof dji_glasses); do grep -q natartos /proc/$p/maps 2>/dev/null && echo ours=$p '
            '|| echo stock=$p; done')


def model_gate(adb):
    """Refuse to touch anything unless the device says it is a Goggles 3. Read-only."""
    product = adb.shell('getprop ro.product.device').strip()
    if product != GOGGLES3_PRODUCT:
        raise SystemExit('these goggles report ro.product.device=%s, only %s (Goggles 3) is supported; '
                         'nothing was changed' % (product or '(empty)', GOGGLES3_PRODUCT))
    return product


def _vendor_mount(mount_out):
    """(device, options) of the /vendor line of `mount`, or None."""
    for line in mount_out.splitlines():
        t = line.split()
        if len(t) >= 6 and t[1] == 'on' and t[2] == '/vendor':
            return t[0], t[5].strip('()')
        if len(t) >= 4 and t[1] == '/vendor':
            return t[0], t[3]
    return None


def _is_dm(dev):
    return dev.startswith(('/dev/block/dm-', '/dev/block/mapper/', '/dev/dm-'))


def vendor_gate(adb, log=print):
    """Refuse before making /vendor writable if it is a verified device or not a Goggles 3."""
    m = _vendor_mount(adb.shell('mount'))
    if m is None:
        raise SystemExit('/vendor not found in the mount table; nothing was changed')
    dev, opts = m
    if _is_dm(dev):
        raise SystemExit('/vendor is a verified (dm) device %s; nothing was changed' % dev)
    product = model_gate(adb)
    log('      /vendor gate ok: %s (%s), %s' % (dev, opts, product))


def vendor_readonly(adb, log=print):
    """Remount /vendor read-only and confirm it with `mount`. Never raises."""
    try:
        adb.shell('mount -o remount,ro /vendor')
        m = _vendor_mount(adb.shell('mount'))
    except Exception:  # noqa: BLE001 - reported below
        m = None
    if m and 'ro' in m[1].split(','):
        log('      /vendor is read-only again')
        return True
    log('WARNING: /vendor could not be made read-only; it stays writable until the goggles are powered off.')
    return False


def ui_state(adb):
    """{'svc': init.svc.dji_glasses, 'loop': [pid], 'ours': [pid], 'stock': [pid]}. Read-only."""
    st = {'svc': '', 'loop': [], 'ours': [], 'stock': []}
    for ln in adb.shell(UI_STATE).split():
        k, _, v = ln.partition('=')
        if k == 'svc':
            st['svc'] = v
        elif k in st and v.isdigit():
            st[k].append(v)
    return st


def _stock_ok(st):
    return st['svc'] == 'running' and bool(st['stock']) and not st['ours'] and not st['loop']


def stop_watchdog(adb, log=print):
    """End a watchdog left by the upstream Windows version, so it cannot act while we remove files.

    This port does not install one; if none runs this is a no-op. A running watchdog gets the
    stop request and time to finish its own clean stop (receiver, stock screen, /vendor ro,
    SELinux). Whatever is left is killed; our own restore steps below then finish the job."""
    state = adb.shell('cat %s 2>/dev/null' % WD_STATE).strip()
    if state not in ('watching', 'acting'):
        return state
    log('      an older watchdog is running; asking it to stop')
    adb.shell('touch %s' % WD_STOP)
    for _ in range(30):
        time.sleep(1)
        state = adb.shell('cat %s 2>/dev/null' % WD_STATE).strip()
        if state in ('done', 'blocked', '') or state not in ('watching', 'acting'):
            break
    adb.shell('for p in $(pidof sh); do [ "$p" != "$$" ] && case "$(cat /proc/$p/cmdline 2>/dev/null)" '
              'in *natartos_watchdo[g].s[h]*) kill -9 $p;; esac; done; '
              'rm -f %s/natartos_watchdog.pid %s %s/natartos_watchdog.alive' % (TMP, WD_STOP, TMP))
    return state


def restore_stock_ui(adb, log=print):
    """End the inject loop and our dji_glasses, then start the goggles' own screen service."""
    st = ui_state(adb)
    if _stock_ok(st):
        adb.shell('rm -f %s' % INJECT_PID)
        return True
    adb.shell('kill -9 %s 2>/dev/null; rm -f %s' % (' '.join(st['loop']), INJECT_PID))
    if st['ours']:
        adb.shell('kill %s 2>/dev/null' % ' '.join(st['ours']))
        for _ in range(5):
            time.sleep(1)
            st = ui_state(adb)
            if not st['ours']:
                break
        else:
            adb.shell('kill -9 %s 2>/dev/null' % ' '.join(st['ours']))
            time.sleep(1)
    st = ui_state(adb)
    if st['svc'] != 'running':
        adb.shell('start dji_glasses')
    for _ in range(10):
        time.sleep(1)
        st = ui_state(adb)
        if _stock_ok(st):
            log("      the goggles run their own dji_glasses again (nothing of ours loaded)")
            return True
    log("WARNING: the goggles' own screen program did not come back (service %s, ours %d, theirs %d)."
        % (st['svc'] or 'unknown', len(st['ours']), len(st['stock'])))
    log(RECOVERY)
    return False


def _restore_file_address(adb):
    """Address from a well-formed restore file, or None. Read-only."""
    parts = adb.shell('cat %s 2>/dev/null' % SELINUX_RESTORE).split()
    if len(parts) != 3:
        return None
    try:
        addr, byte, expect = (int(p, 16) for p in parts)
    except ValueError:
        return None
    if byte != addr + 1 or expect != SELINUX_PERMISSIVE:
        return None
    return addr


def _selinux_restore_target(adb):
    """Address from the restore file if it is well formed and still permissive, else a known build
    or the structural search."""
    addr = _restore_file_address(adb)
    if addr is not None and _devmem_read(adb, addr, 32) == SELINUX_PERMISSIVE:
        return addr
    return _selinux_address(adb)


def restore_enforcing(adb, log=print):
    """Put SELinux back to enforcing: one write, only where the 4 bytes still read permissive.

    The restore file is authoritative even when getenforce lags behind a write (it can still say
    enforcing for a while). Without a restore file, getenforce decides whether anything is owed.
    The file is used once and removed before the write, so a read-back mismatch can never lead to
    a second write later."""
    try:
        addr = _restore_file_address(adb)
        if addr is not None:
            word = _devmem_read(adb, addr, 32)
            if word != SELINUX_PERMISSIVE:
                adb.shell('rm -f %s' % SELINUX_RESTORE)
                if word == SELINUX_ENFORCING:
                    log('      SELinux state at %s reads enforcing; nothing written' % _hex(addr))
                    return True
                log('SELinux report (nothing written): address=%s, read=%s, expected the permissive value'
                    % (_hex(addr), _hex(word, 8)))
                log(RECOVERY)
                return False
        else:
            if not _selinux_is_permissive(adb):
                adb.shell('rm -f %s' % SELINUX_RESTORE)
                log('      SELinux is enforcing; nothing to restore')
                return True
            addr = _selinux_address(adb)
            word = None if addr is None else _devmem_read(adb, addr, 32)
            if addr is None or word != SELINUX_PERMISSIVE:
                log('SELinux report (nothing written): address=%s, read=%s, expected the permissive value'
                    % (_hex(addr), _hex(word, 8)))
                log(RECOVERY)
                return False
        adb.shell('rm -f %s' % SELINUX_RESTORE)
        adb.shell('busybox devmem 0x%X 8 0x01' % (addr + 1))
        back = _devmem_read(adb, addr + 1, 8)
        if back != 1:
            log('SELinux report (read-back mismatch): address=%s, read_back=%s; no second write.'
                % (_hex(addr), _hex(back, 2)))
            log(RECOVERY)
            return False
        log('      SELinux state at %s set back to enforcing' % _hex(addr))
        return True
    except Exception as e:  # noqa: BLE001 - the uninstall report says what to do
        log('SELinux restore failed (%s).' % e)
        log(RECOVERY)
        return False


def _cleanup_failed_deploy(adb, log=print):
    """Best-effort cleanup after a failed deploy. Never hides the original error."""
    log('      cleaning up after the failed setup...')
    try:
        adb.shell('busybox pkill -9 eyepiece_bridge 2>/dev/null')
    except Exception:  # noqa: BLE001 - best effort
        pass
    try:
        restore_stock_ui(adb, log=log)
    except Exception as e:  # noqa: BLE001 - best effort
        log('      could not bring the stock screen back (%s)' % e)
    try:
        vendor_readonly(adb, log=log)
    except Exception:  # noqa: BLE001 - best effort
        pass
    try:
        restore_enforcing(adb, log=log)
    except Exception:  # noqa: BLE001 - best effort
        pass


def uninstall(adb, log=print):
    """--uninstall: remove the receiver from the goggles and leave them in their own state.

    Order matters: stop the receiver and bring the stock screen back while SELinux is still
    permissive, remove files, set /vendor read-only, and only then write enforcing back. The
    finally block runs even on Ctrl+C, so the goggles are not left writable or permissive."""
    log('[1/5] checking the goggles...')
    model_gate(adb)
    vendor_gate(adb, log=log)
    ok = True
    blocked = False
    try:
        log('[2/5] stopping the receiver...')
        blocked = stop_watchdog(adb, log=log) == 'blocked'
        adb.shell('busybox pkill -9 eyepiece_bridge 2>/dev/null')
        if not restore_stock_ui(adb, log=log):
            ok = False
        log('[3/5] removing the receiver files...')
        adb.shell('mount -o remount,rw /vendor')
        adb.shell('rm -rf /vendor/natartos')
        names = ' '.join(n for n in OUR_TMP_FILES if n != 'natartos_selinux.restore')
        adb.shell('cd %s && rm -f %s' % (TMP, names))
        # natartos_loader.so writes these directly under /data, outside /data/local/tmp.
        adb.shell('rm -f %s' % ' '.join('/data/' + n for n in OUR_DATA_FILES))
        adb.shell('sync')
    finally:
        log('[4/5] setting /vendor read-only...')
        if not vendor_readonly(adb, log=log):
            ok = False
        log('[5/5] setting SELinux back to enforcing...')
        if blocked:
            log('SELinux: an earlier watchdog reported a failed write; no second write is made.')
            log(RECOVERY)
            ok = False
        elif not restore_enforcing(adb, log=log):
            ok = False
    left = adb.shell('ls -d /vendor/natartos '
                     + ' '.join('%s/%s' % (TMP, n) for n in OUR_TMP_FILES)
                     + ' ' + ' '.join('/data/' + n for n in OUR_DATA_FILES)
                     + ' 2>/dev/null')
    left = [w for w in left.split() if w.startswith(('/vendor/natartos', TMP, '/data/.natartos'))]
    if left:
        log('Some receiver files are still on the goggles: ' + ' '.join(left))
        ok = False
    if ok:
        log(UNINSTALL_DONE)
    else:
        log('Uninstall did not finish cleanly. ' + RECOVERY)
    return ok


def main():
    p = argparse.ArgumentParser(description='Deploy Eyepiece to Goggles 3 and stream the PC screen.')
    p.add_argument('--adb')
    p.add_argument('--no-stream', action='store_true', help='deploy only, do not start the sender')
    p.add_argument('--source', choices=('desktop', 'test'), default='desktop')
    p.add_argument('--keyframe-seconds', type=int, default=1)
    args, rest = p.parse_known_args()

    adb = Adb(find_adb(args.adb))
    if not adb.online():
        raise SystemExit('no adb device. Enable ADB first: python goggles_usb.py then enable().')
    deploy(adb)
    if args.no_stream:
        print('Deployed. Start the stream with: python eyepiece-pc/eyepiece_pc.py', flush=True)
        return
    print('Streaming the desktop to the goggles (Ctrl+C to stop)...', flush=True)
    # In-process so this works both from the dev tree and a frozen build (no
    # python/sys.executable script to relaunch when frozen).
    import eyepiece_pc
    eyepiece_pc.main(['--source', args.source, '--keyframe-seconds', str(args.keyframe_seconds),
                      '--headtrack', *rest])


if __name__ == '__main__':
    main()
