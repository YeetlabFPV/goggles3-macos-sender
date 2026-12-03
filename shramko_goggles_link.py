"""Shramko Goggles Link - one launcher: plug in the goggles, see your monitor.

Windows 10/11 and macOS (the macOS port is experimental: see docs/MACOS.md).

Run it and it does the rest, whatever the computer looks like:

  1. waits for DJI Goggles 3 on USB (no need to start it in any particular order);
  2. reaches the goggles through the USB driver the computer already has (on Windows it
     can bind the in-box WinUSB driver by itself; on macOS libusb needs no driver setup);
  3. closes DJI Assistant 2 if it is open, because it keeps the goggles to itself;
  4. turns on the goggles' service mode (temporary, gone after a power cycle), installs the
     receiver and starts streaming the desktop;
  5. picks an encoder that works here (x264 first on macOS, VideoToolbox as an
     alternative; NVIDIA, AMD, Intel or x264 on Windows) and only says "ready" once
     the goggles report frames;
  6. keeps a log of every run (LOCALAPPDATA\\ShramkoGogglesLink\\logs on Windows,
     ~/Library/Application Support/ShramkoGogglesLink/logs on macOS).

    python shramko_goggles_link.py            # the normal run
    python shramko_goggles_link.py --selfcheck
    python shramko_goggles_link.py --uninstall  # remove the receiver, restore SELinux

AGPL-3.0-or-later.
"""
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

__version__ = '1.2.0'

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'orchestrator'))
sys.path.insert(0, str(HERE / 'eyepiece-pc'))

ISSUES = 'https://github.com/AndriiShramko/shramko-goggles-link/issues'
PAGE = 'https://drony-bydgoszcz.flyreelstudio.eu/en/dji-goggles/'
DJI_ASSISTANT = 'https://www.dji.com/downloads/softwares/dji-assistant-2-consumer-drones-series'

OS_NAME = 'macOS' if sys.platform == 'darwin' else 'Windows'
THIS = 'This Mac' if sys.platform == 'darwin' else 'This PC'
THIS_LOWER = 'this Mac' if sys.platform == 'darwin' else 'this PC'


def pnp_module():
    """The platform's USB/PnP helper (imported lazily; winpnp is Windows-only)."""
    if sys.platform == 'darwin':
        import macos_pnp
        return macos_pnp
    import winpnp
    return winpnp


# ---------------------------------------------------------------------------------------------
# Log: everything the window shows also goes to a file, so a failed run can be read afterwards
# ---------------------------------------------------------------------------------------------

class Tee:
    def __init__(self, stream, fh):
        self.stream, self.fh = stream, fh

    def write(self, s):
        try:
            self.stream.write(s)
        except Exception:  # noqa: BLE001
            pass
        try:
            self.fh.write(s)
            self.fh.flush()
        except Exception:  # noqa: BLE001
            pass
        return len(s)

    def flush(self):
        try:
            self.stream.flush()
        except Exception:  # noqa: BLE001
            pass

    def reconfigure(self, **_kw):
        pass

    def isatty(self):
        return False


LOG = {'path': None, 'fh': None, 'console': None}


def start_log():
    root = (Path(os.environ.get('LOCALAPPDATA') or Path.home()) if os.name == 'nt' else
            Path.home() / 'Library' / 'Application Support')
    base = root / 'ShramkoGogglesLink' / 'logs'
    try:
        base.mkdir(parents=True, exist_ok=True)
        old = sorted(base.glob('run-*.log'))
        for f in old[:-19]:
            f.unlink(missing_ok=True)
        path = base / time.strftime('run-%Y%m%d-%H%M%S.log')
        fh = open(path, 'w', encoding='utf-8', errors='replace')
    except OSError:
        return
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding='utf-8', errors='replace', line_buffering=True)
        except Exception:  # noqa: BLE001
            pass
    LOG.update(path=path, fh=fh, console=sys.stdout)
    sys.stdout = Tee(sys.stdout, fh)
    sys.stderr = Tee(sys.stderr, fh)


def log_only(text):
    """Details for the log file that would only be noise in the window."""
    if LOG['fh']:
        try:
            LOG['fh'].write(text.rstrip('\n') + '\n')
            LOG['fh'].flush()
        except Exception:  # noqa: BLE001
            pass


def console_status(line):
    """A status line that overwrites itself in the window (and is not written to the log)."""
    out = LOG['console'] or sys.stdout
    try:
        out.write('\r' + line[:118].ljust(118))
        out.flush()
    except Exception:  # noqa: BLE001
        pass


def say(text=''):
    print(text, flush=True)


# ---------------------------------------------------------------------------------------------

def selfcheck():
    """Print one PASS/FAIL line per prerequisite. Return 0 if all pass else 1."""
    ok = True
    import eyepiece_pc
    import deploy_goggles3 as deploy
    import goggles_usb
    try:
        ff = eyepiece_pc.find_ffmpeg()
        enc = subprocess.run([ff, '-hide_banner', '-encoders'], capture_output=True, text=True).stdout or ''
        have = [e for e in eyepiece_pc.ENCODERS if e in enc]
        if 'libx264' in have:
            print('PASS  ffmpeg: %s (encoders: %s)' % (ff, ', '.join(have)))
        else:
            ok = False
            print('FAIL  ffmpeg: %s has no software encoder (found: %s)' % (ff, ', '.join(have)))
    except BaseException as e:  # noqa: BLE001
        ok = False
        print('FAIL  ffmpeg: %s' % e)
    try:
        adb = deploy.find_adb()
        r = subprocess.run([adb, 'version'], capture_output=True, text=True, env=deploy.ADB_ENV)
        print('PASS  adb: %s (%s)' % (adb, (r.stdout or '').splitlines()[0].strip()))
    except BaseException as e:  # noqa: BLE001
        ok = False
        print('FAIL  adb: %s' % e)
    if sys.platform == 'darwin':
        try:
            from _paths import bundled_exe
            helper = bundled_exe('native-capture')
            if helper and os.path.isfile(helper):
                print('PASS  native window capture: %s' % helper)
            else:
                ok = False
                print('FAIL  native window capture: bundled helper missing')
        except BaseException as e:  # noqa: BLE001
            ok = False
            print('FAIL  native window capture: %s' % e)
    try:
        mods = [m for m in deploy.MODS + ['natartos_loader.so', 'eyepiece_bridge', 'inject.sh']
                if not (deploy.DIST / m).is_file()]
        if mods:
            ok = False
            print('FAIL  receiver files missing: %s' % ', '.join(mods))
        else:
            print('PASS  receiver files for the goggles: %s' % deploy.DIST)
    except BaseException as e:  # noqa: BLE001
        ok = False
        print('FAIL  receiver files: %s' % e)
    w = pnp_module()
    nodes = w.list_goggles()
    m = w.mode(nodes)
    if m == 'absent':
        print('INFO  goggles: not connected right now (connect them and run the program)')
    else:
        print('PASS  goggles on USB, mode: %s' % m)
        print(w.describe(nodes))
        try:
            g = goggles_usb.Goggles.open()
            print('PASS  USB link: %s' % g.driver)
        except goggles_usb.NoDriver as e:
            print('INFO  USB link: %s' % e)
        except BaseException as e:  # noqa: BLE001
            print('INFO  USB link: %s' % e)
    if os.name == 'nt':
        print('INFO  DJI USB libraries on this PC: %s'
              % (', '.join(goggles_usb.libusb0_dlls()) or 'none (not needed)'))
    else:
        try:
            import usb.core
            backend = goggles_usb.libusb_backend()
            if backend is None:
                raise goggles_usb.NoDriver(None, 'libusb-1.0 not found')
            be = usb.core.find(backend=backend)
            name = be.backend.__class__.__name__ if be is not None else backend.__class__.__name__
            print('PASS  libusb backend: %s' % name)
        except BaseException as e:  # noqa: BLE001
            ok = False
            print('FAIL  PyUSB/libusb: %s (brew install libusb, or build it into ~/.local/lib; '
                  'python3 -m pip install pyusb)' % e)
    print('selfcheck: %s' % ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1


def bind_winusb_elevated(argv):
    """Entry point of the elevated copy: `--bind-winusb <instance id> <model> <result file>`."""
    inst, model, result = argv[0], argv[1], argv[2]
    lines = []
    code = 0
    try:
        import winpnp
        winpnp.bind_winusb(inst, model=model, log=lines.append)
        lines.append('OK')
    except BaseException as e:  # noqa: BLE001
        code = 1
        lines.append('ERROR: %s' % e)
    try:
        with open(result, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines))
    except OSError:
        pass
    return code


def setup_winusb(instance_id, model, why):
    """Bind Windows' own WinUSB driver to one interface of the goggles (asks for administrator rights)."""
    import tempfile
    import winpnp
    say()
    say('First run on this PC: the goggles need a one-time USB setup in Windows (no DJI software required).')
    say('Windows will now ask "Do you want to allow this app to make changes?" - choose Yes.')
    log_only('driver setup for %s (%s): %s' % (instance_id, model, why))
    result = os.path.join(tempfile.gettempdir(), 'shramko-goggles-driver-%d.txt' % os.getpid())
    try:
        os.remove(result)
    except OSError:
        pass
    args = ['--bind-winusb', instance_id, model, result]
    if winpnp.is_admin():
        code = bind_winusb_elevated(args[1:])
    else:
        code = winpnp.run_elevated(args)
    text = ''
    try:
        text = open(result, encoding='utf-8').read()
        os.remove(result)
    except OSError:
        pass
    log_only('driver setup: exit=%r\n%s' % (code, text))
    if code == 0 and 'OK' in text:
        say('Driver is set up.')
        time.sleep(2)
        return True
    if code is None:
        say('The Windows confirmation was declined, so the driver was not set up.')
    else:
        say('Driver setup did not work: %s' % (text.strip().splitlines() or ['no details'])[-1])
    return False


def restore_usb():
    """Undo setup_winusb: give the goggles' control interface back to Windows' normal driver choice.

    Needed only when DJI Assistant 2 is installed AFTER this program set up WinUSB and then does not
    see the goggles: with the node removed, Windows picks DJI's own driver on the next scan.
    """
    if os.name != 'nt':
        say('Nothing to undo on macOS: libusb is used directly, no USB driver is ever changed.')
        return 0
    import winpnp
    nodes = [n for n in winpnp.list_goggles() if n['mi'] in (3, 4, 5, 6, 7) and (n['service'] or '').upper() == 'WINUSB']
    if not nodes:
        say('Nothing to undo: the goggles are not connected in their normal mode, or their USB interface is\n'
            'not on the WinUSB driver. Switch the goggles off and on, connect them and run this again.')
        return 0
    if not winpnp.is_admin():
        say('Windows will ask "Do you want to allow this app to make changes?" - choose Yes.')
        code = winpnp.run_elevated(['--restore-usb'])
        say('Done. DJI Assistant 2 can use the goggles again.' if code == 0 else
            'Not changed (the Windows confirmation was declined or the step failed).')
        return 0 if code == 0 else 1
    for n in nodes:
        subprocess.run(['pnputil', '/remove-device', n['id']], capture_output=True)
    time.sleep(1.5)
    subprocess.run(['pnputil', '/scan-devices'], capture_output=True)
    time.sleep(4)
    left = [n for n in winpnp.list_goggles() if n['mi'] == 4 and (n['service'] or '').upper() == 'WINUSB']
    return 1 if left else 0


class Fatal(Exception):
    """A problem the person has to act on; the message says what to do."""


HINT_AFTER_S = 12          # no goggles for this long: say what the computer sees and what to do
REMIND_EVERY_S = 60        # then one line every minute, so the window never looks dead
SILENT_HINT_S = 25         # on USB but not answering for this long: most likely switched off, charging

POWER_ON = 'press the power button once, then press it again and hold for 2 seconds'


def _ago(seconds):
    return '%d min' % (seconds // 60) if seconds >= 60 else '%d s' % seconds


class AbsentWait:
    """The goggles are not on USB. Keep the person informed instead of showing one line forever.

    Found out the hard way (2026-11-29): goggles that sleep, that are switched off, or that were
    switched on before the cable went in are completely silent on USB - the computer shows nothing
    at all, so the only thing a program can do is say so and say what to do.
    """

    def __init__(self, winpnp, first=True):
        self.winpnp = winpnp
        self.t0 = time.monotonic()
        self.hinted = False
        self.last_line = self.t0
        self.last_scan = 0.0
        self.baseline = {}
        self.told = {}
        try:
            self.baseline = winpnp.usb_devices()
        except Exception as e:  # noqa: BLE001
            log_only('USB list failed: %r' % e)
        say('Waiting for the goggles: switch DJI Goggles 3 on and connect them to this computer '
            'with the USB-C cable...' if first else
            'Waiting for the goggles to appear on USB again...')
        log_only('USB devices at this moment: %s'
                 % ('; '.join(winpnp.usb_label(n) for n in self.baseline.values()) or 'none'))

    def _new_devices(self, nodes):
        """Say once about every USB device that appeared while waiting and is not the goggles."""
        devs = self.winpnp.usb_devices(nodes)
        for key in [k for k in self.told if k not in devs]:
            del self.told[key]                      # unplugged: a new attempt is reported again
        for key, n in devs.items():
            if key in self.baseline or key in self.told:
                continue
            self.told[key] = n
            if self.winpnp.usb_failed(n):
                say('%s noticed a device on a USB port just now but could not identify it ("%s").\n'
                    '  That is what a charge-only or damaged cable, a loose plug or a weak port looks like.\n'
                    '  Use the USB-C cable from the goggles\' box and a port on the computer itself.'
                    % (OS_NAME, n['name']))
            elif n['vid'] == 0x2CA3:
                say('A DJI device appeared on USB, but it is not the goggles: %s.\n'
                    '  This program works with DJI Goggles 3.' % self.winpnp.usb_label(n))
            else:
                say('A USB device appeared, but it is not the goggles: %s.' % self.winpnp.usb_label(n))
        for key in [k for k in self.baseline if k not in devs]:
            del self.baseline[key]                  # was there at the start, gone now: report if it returns

    def _sees(self, nodes):
        """Lines describing what the computer sees on USB right now."""
        w = self.winpnp
        devs = w.usb_devices(nodes)
        lines = []
        dji = w.other_dji(nodes)
        if dji:
            lines.append('a DJI device that is not the goggles: %s' % ', '.join(w.usb_label(n) for n in dji))
        else:
            lines.append('no DJI device on any USB port')
        failed = [n for n in devs.values() if w.usb_failed(n)]
        if failed:
            lines.append('%d USB device(s) that %s could not identify - a cable or port problem'
                         % (len(failed), OS_NAME))
        try:
            known = w.known_goggles()
        except Exception:  # noqa: BLE001
            known = []
        if known:
            lines.append('%s worked on %s before, so the USB setup is fine' % (' and '.join(known), THIS_LOWER))
        else:
            lines.append('%s has never seen DJI goggles on USB yet' % THIS_LOWER)
        return lines

    def tick(self):
        now = time.monotonic()
        if now - self.last_scan < 2.0:
            return
        self.last_scan = now
        try:
            nodes = self.winpnp.usb_nodes()
            self._new_devices(nodes)
            waited = now - self.t0
            if not self.hinted and waited >= HINT_AFTER_S:
                self.hinted = True
                self.last_line = now
                say()
                say('No goggles on USB after %d seconds. %s sees right now:' % (waited, THIS))
                for line in self._sees(nodes):
                    say('  - ' + line)
                say('What to do - leave the cable connected and put the goggles on:')
                say('  1. Their screen stays dark: they are switched off (goggles that nobody wears fall asleep\n'
                    '     and switch off after 10 minutes). Switch them on:\n'
                    '     %s.' % POWER_ON)
                say('  2. Their screen is lit, but this window still waits: switch the goggles off and on again\n'
                    '     with the cable connected. Goggles that were switched on before the cable went in keep\n'
                    '     their USB port in "phone" mode, and the computer does not see them at all.')
                say('  3. Still nothing: the cable or the port. Use the USB-C cable from the goggles\' box (a\n'
                    '     charge-only cable gives power and nothing else) and a port on the computer itself, not a hub.')
                say('This window keeps waiting and goes on by itself as soon as the goggles appear.')
                say()
            elif self.hinted and now - self.last_line >= REMIND_EVERY_S:
                self.last_line = now
                say('Still waiting for the goggles (%s). %s sees %s.'
                    % (_ago(waited), THIS, self._sees(nodes)[0]))
        except Exception as e:  # noqa: BLE001 - explaining must never stop the waiting
            log_only('wait hint failed: %r' % e)


def reach_service_mode(adb, first=True):
    """Bring the goggles into service (ADB) mode whatever state the computer and goggles are in."""
    import goggles_usb
    winpnp = pnp_module()
    wait = None
    seen = False               # the goggles were on USB at least once during this call
    absent_since = None
    busy_rounds = 0
    silent_since = None
    silent_line = 0.0
    driver_tries = 0
    unsettled = 0
    odd_said = False
    adb_since = None
    adb_bound = False
    while True:
        if adb.find_goggles():
            if wait is not None:
                say('The goggles are back on USB.')
            return
        nodes = winpnp.list_goggles()
        m = winpnp.mode(nodes)
        if m == 'absent':
            now = time.monotonic()
            if absent_since is None:
                absent_since = now
            # The goggles leave USB for a few seconds on their own when they change mode; only a
            # longer absence (or never having seen them) is worth a line in the window.
            if wait is None and (not seen or now - absent_since > 5):
                wait = AbsentWait(winpnp, first and not seen)
            if wait is not None:
                wait.tick()
            adb_since = silent_since = None
            unsettled = 0
            time.sleep(1.0)
            continue
        absent_since = None
        seen = True
        if wait is not None:
            say('Goggles found on USB (%s).' % (winpnp.goggles_name(nodes) or 'DJI device 2CA3:0020'))
            wait = None
            time.sleep(2.0)            # let the OS finish attaching the interfaces
            continue
        if m == 'adb':
            if adb_since is None:
                adb_since = time.monotonic()
                say('Service mode is on. Waiting for %s to attach it (the first time can take a minute)...'
                    % OS_NAME)
            waited = time.monotonic() - adb_since
            node = next((n for n in nodes if n['mi'] == 2), None)
            if (os.name == 'nt' and node and waited > 20 and not adb_bound and
                    (node['problem'] or not node['service'])):
                adb_bound = True       # older Windows without the in-box ADB entry: bind WinUSB ourselves
                log_only('ADB interface has no driver:\n' + winpnp.describe(nodes))
                setup_winusb(node['id'], 'ADB Device', 'service-mode interface')
                adb.kill_server()
            elif waited > 45 and int(waited) % 30 == 0:
                adb.kill_server()      # a stale adb server sometimes misses a new device
            if waited > 150:
                log_only(winpnp.describe(nodes))
                raise Fatal('The goggles are in service mode but %s did not attach them.\n'
                            '  Unplug the USB cable, plug it in again and run this program again.' % OS_NAME)
            time.sleep(1.0)
            continue
        # stock mode: send the enable command over the control interface
        adb_since = None
        try:
            g = goggles_usb.Goggles.open()
        except goggles_usb.NotConnected:
            continue
        except goggles_usb.NoDriver as e:
            # Right after plugging in the OS is still attaching interfaces (on Windows also
            # installing its own drivers). A half-built device list must not trigger a
            # driver setup that nobody needs.
            unsettled += 1
            if unsettled <= (20 if e.instance_id is None else 4):
                if unsettled == 6:
                    say('%s is still setting up the goggles\' USB connection. Waiting...' % OS_NAME)
                time.sleep(1.5)
                continue
            log_only('no usable driver: %s\n%s' % (e, winpnp.describe(nodes)))
            if os.name != 'nt':
                # macOS: there is no driver to bind. This means PyUSB/libusb is missing,
                # access was denied, or another program holds the interface.
                raise Fatal('libusb cannot reach the goggles\' DUML interface.\n'
                            '  Quit DJI Assistant if it is running, then check the prerequisites:\n'
                            '    brew install libusb\n'
                            '    python3 -m pip install pyusb\n'
                            '  Details: %s' % e)
            if e.instance_id is None:
                # on USB for half a minute, but the control interface never showed up
                if not odd_said:
                    odd_said = True
                    say('Windows shows the goggles on USB, but without the interface this program talks to.\n'
                        '  Pull the USB-C cable out, wait 5 seconds and plug it in again.\n'
                        '  This window continues by itself.')
                time.sleep(3.0)
                continue
            driver_tries += 1
            if driver_tries <= 2 and setup_winusb(e.instance_id, 'WinUsb Device', str(e)):
                unsettled = 0
                continue
            raise Fatal('Windows has no working USB driver for the goggles and it could not be set up.\n'
                        '  Either run this program again and choose Yes in the Windows confirmation,\n'
                        '  or install DJI Assistant 2 (Consumer Drones Series) and run this program again:\n'
                        '  %s' % DJI_ASSISTANT)
        unsettled = 0
        if g.adb_mode:
            time.sleep(1.0)
            continue
        log_only('USB link: %s; interfaces: %s' % (g.driver, '; '.join(g.iface_summary)))
        try:
            info = g.detect()
        except goggles_usb.UsbBusy as e:
            busy_rounds += 1
            log_only('USB link busy: %s' % e)
            procs = winpnp.dji_assistant_processes()
            if procs and busy_rounds <= 3:
                say('DJI Assistant 2 is open and keeps the goggles to itself. Closing it...')
                closed, left = winpnp.close_dji_assistant()
                log_only('closed %d DJI Assistant process(es), %d left' % (closed, left))
                time.sleep(2.0)
                continue
            if busy_rounds == 1 or busy_rounds % 10 == 0:
                say('Another program is using the goggles over USB. Close DJI Assistant 2 and any other DJI '
                    'program - this window continues by itself.')
            if busy_rounds > 150:
                raise Fatal('Another program keeps the goggles busy. Close DJI Assistant 2, or restart the '
                            'computer, and run this program again.')
            time.sleep(2.0)
            continue
        if not info.get('handshake_ok'):
            # On USB but silent. Seen live: goggles that are switched off while the cable is in sit in
            # a charging mode that still shows all the USB interfaces - and answers nothing.
            now = time.monotonic()
            if silent_since is None:
                silent_since = now
                silent_line = 0.0
                say('The goggles are connected but not answering yet (they may still be starting up). Waiting...')
            quiet = now - silent_since
            if quiet >= SILENT_HINT_S and not silent_line:
                silent_line = now
                say()
                say('The goggles are on USB but have been silent for %d seconds.' % quiet)
                say('  Most likely they are switched off and only charging: goggles that were left alone fall\n'
                    '  asleep and switch off after 10 minutes, and off-but-charging still looks connected.\n'
                    '  Switch them on: %s.\n'
                    '  If they are on and show their normal view, switch them off and on again.' % POWER_ON)
                log_only(winpnp.describe(nodes))
                say('This window keeps waiting and goes on by itself.')
                say()
            elif silent_line and now - silent_line >= REMIND_EVERY_S:
                silent_line = now
                say('Still no answer from the goggles (%s). Switch them on:\n  %s.' % (_ago(quiet), POWER_ON))
            time.sleep(2.0)
            continue
        silent_since = None
        model = info.get('model') or ('DJI goggles (%s)' % info.get('device_id'))
        say('%s, firmware %s - turning on service mode (temporary, until the goggles are switched off)...'
            % (model, info.get('firmware')))
        if 'Goggles 3' not in model:
            say('Note: this version is tested on DJI Goggles 3. Trying anyway.')
        try:
            ok = g.enable(log=lambda s: log_only('    ' + s))
        except goggles_usb.UsbBusy:
            continue
        if not ok:
            raise Fatal('The goggles refused the service-mode command (firmware %s).\n'
                        '  Tell us the firmware version: %s' % (info.get('firmware'), ISSUES))
        time.sleep(2.0)


def environment_report():
    lines = ['Shramko Goggles Link %s%s' % (__version__, ' (single file)' if getattr(sys, 'frozen', False) else ''),
             '%s: %s' % (OS_NAME, platform.platform()),
             'Processor: %s (%s logical cores)' % (platform.processor(), os.cpu_count())]
    try:
        w = pnp_module()
        lines.append('Graphics: %s' % '; '.join(w.display_adapters()))
        if os.name == 'nt':
            import goggles_usb
            lines.append('DJI USB libraries: %s' % (', '.join(goggles_usb.libusb0_dlls()) or 'none'))
        else:
            lines.append('USB backend: PyUSB / libusb-1.0 (no driver setup needed)')
        lines.append('DJI Assistant running: %s'
                     % (', '.join(n for _p, n, _x in w.dji_assistant_processes()) or 'no'))
        everything = w.usb_nodes()
        nodes = w.list_goggles(everything)
        lines.append('Goggles on USB: %s %s\n%s' % (w.mode(nodes), w.goggles_name(nodes), w.describe(nodes)))
        lines.append('Other DJI devices on USB: %s'
                     % (', '.join(w.usb_label(n) for n in w.other_dji(everything)) or 'none'))
        lines.append('Goggles seen on %s before: %s'
                     % (THIS_LOWER, ', '.join(w.known_goggles()) or 'none'))
    except Exception as e:  # noqa: BLE001
        lines.append('environment probe failed: %r' % e)
    return '\n'.join(lines)


def forward_stream_args(argv):
    """Sender options the user gave on the launcher, together with their values.

    Only the flag used to be forwarded (e.g. '--encoder' without 'libx264'),
    which made argparse fail with "expected one argument"; and --display was
    dropped, so a second screen could not be chosen on macOS. Both `--opt value`
    and `--opt=value` are accepted.
    """
    value_opts = ('--encoder', '--capture', '--fps', '--frames', '--display',
                  '--mbit', '--blind-seconds', '--ffmpeg', '--opentrack-port')
    flag_opts = ('--fps-overlay',)   # show the receiver's fps in the picture (macOS)
    out, i = [], 0
    while i < len(argv):
        name = argv[i].split('=', 1)[0]
        if name in value_opts:
            out.append(argv[i])
            if '=' not in argv[i] and i + 1 < len(argv):
                out.append(argv[i + 1])
                i += 1
        elif name in flag_opts:
            out.append(name)
        i += 1
    return out


def stream_args_for(argv):
    """Launcher defaults plus the user's forwarded sender options.

    The native window path deliberately uses the same arguments as Codex'
    Goggles-3-Spielfenster.command; the desktop path keeps head tracking.
    """
    extra = forward_stream_args(argv)
    args = ['--source', 'desktop']
    if 'nativewindow' not in extra:
        args += ['--keyframe-seconds', '1', '--headtrack', '--quiet']
    return args + extra


def main():
    argv = sys.argv[1:]
    if argv[:1] == ['--bind-winusb']:
        raise SystemExit(bind_winusb_elevated(argv[1:]))
    start_log()
    if '--restore-usb' in argv:
        raise SystemExit(restore_usb())
    if '--selfcheck' in argv:
        raise SystemExit(selfcheck())
    if '--version' in argv:
        say(__version__)
        return

    import deploy_goggles3 as deploy
    import eyepiece_pc

    if sys.platform == 'darwin':
        # The one-file build ships the compiled ScreenCaptureKit helper. Point
        # the sender at the copy PyInstaller extracted, so no Swift compiler and
        # no second download are needed on a friend's Mac.
        from _paths import bundled_exe
        helper = bundled_exe('native-capture')
        if helper and os.path.isfile(helper):
            os.environ.setdefault('SHRAMKO_NATIVE_CAPTURE', helper)

    say('== Shramko Goggles Link %s ==' % __version__)
    if os.name == 'nt':
        try:
            import ctypes
            ctypes.windll.kernel32.SetConsoleTitleW('Shramko Goggles Link %s' % __version__)
        except Exception:  # noqa: BLE001
            pass
    log_only(environment_report())
    adb = deploy.Adb(deploy.find_adb())
    if '--uninstall' in argv:
        say('Uninstall: connect the goggles by data cable and leave them switched on.')
        reach_service_mode(adb, first=True)
        if not deploy.uninstall(adb, log=say):
            raise SystemExit(1)
        return
    stream_args = stream_args_for(argv)
    if 'nativewindow' in stream_args:
        # Interactive one-file start: let macOS show the window picker. Tests
        # can still set SHRAMKO_NATIVE_PICK_WINDOW=0 themselves.
        os.environ.setdefault('SHRAMKO_NATIVE_PICK_WINDOW', '1')
    args = eyepiece_pc.parse_args(stream_args)
    state = {'n': 0}

    def on_stats(line):
        state['n'] += 1
        console_status(line)
        if state['n'] % 10 == 1:
            log_only(line)

    def on_picture(capture, encoder, fps, stats):
        say()
        say('READY: the goggles are showing your screen (%d frames on their display so far).' % stats['shown'])
        say('Put the goggles on. Leave this window open; close it or press Ctrl+C to stop.')
        say()
        log_only('picture confirmed: %s + %s at %d fps' % (capture, encoder, fps))

    args.on_stats = on_stats
    args.on_picture = on_picture
    args.on_goggles_log = lambda line: log_only('[goggles] ' + line)

    rounds = 0
    while True:
        rounds += 1
        reach_service_mode(adb, first=(rounds == 1))
        say('Service mode is on. Installing the receiver in the goggles...')
        try:
            deploy.deploy(adb, log=log_only)
        except (RuntimeError, SystemExit) as e:
            if not adb.find_goggles() and rounds < 5:
                say('The goggles went away during setup. Starting over...')
                time.sleep(2)
                continue
            raise Fatal('Setting up the receiver in the goggles failed: %s\n'
                        '  Switch the goggles off and on, connect them again and run this program again.\n'
                        '  If it repeats, send us the report file named below - it has the firmware version.' % e)
        say('Receiver is running. Starting the picture...')
        try:
            eyepiece_pc.run(args, log=say)
            return
        except eyepiece_pc.GogglesLost as e:
            say()
            say('The connection to the goggles ended (%s).' % e)
            if '--once' in argv:
                return
            say('Leave this window open: the picture comes back by itself when the goggles are there again.')
            time.sleep(3)
        except eyepiece_pc.StreamError as e:
            if os.name == 'nt':
                hint = 'This PC could not encode the screen. Update the graphics driver and run this program again.'
            else:
                hint = ('This Mac could not encode the screen. Grant Screen Recording permission to your '
                        'terminal, check your ffmpeg build (brew install ffmpeg) and try --encoder libx264.')
            raise Fatal('%s\n  %s' % (e, hint))


def _owns_console():
    """True when this program got its own console window (double-click), not a terminal."""
    if os.name != 'nt':
        return False
    try:
        import ctypes
        buf = (ctypes.c_uint * 8)()
        n = ctypes.windll.kernel32.GetConsoleProcessList(buf, 8)
        # a frozen onefile build runs as bootloader + child, both on the console
        return 0 < n <= (2 if getattr(sys, 'frozen', False) else 1)
    except Exception:  # noqa: BLE001
        return False


def _stop_bundled_adb():
    """Stop the adb server that runs from this build's own temp folder, if any.

    Left running, it keeps that folder (bundled ffmpeg, adb: ~150 MB) from being removed at exit.
    An adb server the user started from elsewhere is left alone.
    """
    base = getattr(sys, '_MEIPASS', None)
    if not base:
        return
    adb_name = 'adb.exe' if os.name == 'nt' else 'adb'
    adb = os.path.join(base, adb_name)
    if not os.path.isfile(adb):
        return
    try:
        w = pnp_module()
        mine = [pid for pid, name in w._processes()
                if name.lower() == adb_name and w._process_path(pid).lower().startswith(base.lower())]
        if mine:
            subprocess.run([adb, 'kill-server'], capture_output=True, timeout=15)
    except Exception:  # noqa: BLE001
        pass


def run():
    code = 0
    try:
        main()
    except KeyboardInterrupt:
        say('\nStopped.')
    except SystemExit as e:
        if isinstance(e.code, int) or e.code is None:
            code = e.code or 0
        else:
            code = 1
            say('\nProblem: %s' % e.code)
    except Fatal as e:
        code = 1
        say('\nProblem: %s' % e)
    except Exception as e:  # noqa: BLE001
        code = 1
        import traceback
        log_only(traceback.format_exc())
        say('\nUnexpected problem: %s' % e)
    _stop_bundled_adb()
    if code and sys.argv[1:2] != ['--bind-winusb']:
        if LOG['path']:
            say('\nA report of this run was saved here:\n  %s' % LOG['path'])
            say('If it keeps happening, send that file to us: %s' % ISSUES)
        if _owns_console():
            try:
                input('\nPress Enter to close this window...')
            except (EOFError, KeyboardInterrupt):
                pass
    return code


if __name__ == '__main__':
    sys.exit(run())
