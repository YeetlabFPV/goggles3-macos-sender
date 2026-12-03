"""Offline checks for the macOS port (no goggles, no ffmpeg run needed).

    python3 -m unittest discover -s tests -v

The encoder/AVFoundation tests build the real ffmpeg command lines; the PnP
tests feed system_profiler-shaped JSON to the macOS helper.
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT / 'eyepiece-pc', ROOT / 'orchestrator', ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import eyepiece_pc  # noqa: E402


class ScreenIndexTests(unittest.TestCase):
    LIST = """[AVFoundation indev @ 0x1] AVFoundation video devices:
[AVFoundation indev @ 0x1] [0] FaceTime HD-Kamera
[AVFoundation indev @ 0x1] [1] Capture screen 0
[AVFoundation indev @ 0x1] [2] Capture screen 1
[AVFoundation indev @ 0x1] AVFoundation audio devices:
[AVFoundation indev @ 0x1] [0] MacBook Pro-Mikrofon
"""

    def test_parser_reads_only_video_devices(self):
        self.assertEqual(eyepiece_pc.parse_avfoundation_devices(self.LIST),
                         [(0, 'FaceTime HD-Kamera'), (1, 'Capture screen 0'), (2, 'Capture screen 1')])

    def test_screen_zero_is_not_the_camera(self):
        with mock.patch('eyepiece_pc.subprocess.run',
                        return_value=mock.Mock(stdout='', stderr=self.LIST)):
            self.assertEqual(eyepiece_pc.avfoundation_screen_index('ffmpeg', 0), 1)
            self.assertEqual(eyepiece_pc.avfoundation_screen_index('ffmpeg', 1), 2)

    def test_no_screen_is_a_clear_error(self):
        only_camera = self.LIST.replace('[1] Capture screen 0', '[1] Something else') \
                               .replace('[2] Capture screen 1', '[2] Another thing')
        with mock.patch('eyepiece_pc.subprocess.run',
                        return_value=mock.Mock(stdout='', stderr=only_camera)):
            with self.assertRaises(eyepiece_pc.StreamError):
                eyepiece_pc.avfoundation_screen_index('ffmpeg', 0)


class SenderTests(unittest.TestCase):
    def test_videotoolbox_uses_real_options_and_aud_filter(self):
        cmd = eyepiece_pc.encoder_command('ffmpeg', 'test', 60, 20, 0, 1, frames=6,
                                          encoder='h264_videotoolbox', capture='test', out='null')
        self.assertEqual(cmd[cmd.index('-c:v') + 1], 'h264_videotoolbox')
        self.assertIn('-max_ref_frames', cmd)       # VideoToolbox has no -refs
        self.assertEqual(cmd[cmd.index('-max_ref_frames') + 1], '1')
        self.assertNotIn('-refs', cmd)
        self.assertIn('-realtime', cmd)
        self.assertIn('-prio_speed', cmd)
        self.assertEqual(cmd[cmd.index('-bf') + 1], '0')
        self.assertIn('h264_metadata=aud=insert', cmd)
        self.assertIn('expr:not(mod(n,60))', ' '.join(cmd))

    def test_x264_settings_unchanged(self):
        cmd = eyepiece_pc.encoder_command('ffmpeg', 'test', 60, 20, 0, 1, frames=6,
                                          encoder='libx264', capture='test', out='null')
        x264 = cmd[cmd.index('-x264-params') + 1]
        for part in ('aud=1', 'keyint=60', 'ref=1', 'bframes=0', 'nal-hrd=cbr', 'repeat-headers=1'):
            self.assertIn(part, x264)

    def test_avfoundation_command(self):
        cmd = eyepiece_pc.encoder_command('ffmpeg', 'desktop', 60, 20, 2, 1, frames=6,
                                          encoder='libx264', capture='avfoundation', out='null')
        self.assertEqual(cmd[cmd.index('-f') + 1], 'avfoundation')
        self.assertEqual(cmd[cmd.index('-capture_cursor') + 1], '1')
        self.assertEqual(cmd[cmd.index('-pixel_format') + 1], 'nv12')
        self.assertIn('2:none', cmd)
        self.assertEqual(cmd[cmd.index('-fps_mode') + 1], 'cfr')
        self.assertEqual(cmd[cmd.index('-r') + 1], '60')
        self.assertIn('scale=1920:1080', ' '.join(cmd))

    def test_fps_options(self):
        self.assertEqual(eyepiece_pc.fps_options('avfoundation', 0), [70, 60, 30])
        self.assertEqual(eyepiece_pc.fps_options('avfoundation', 30), [30])
        self.assertEqual(eyepiece_pc.fps_options('avfoundation', 100), [70, 60, 30])
        self.assertEqual(eyepiece_pc.fps_options('ddagrab', 100), [100])

    def test_launcher_forwards_native_window_args(self):
        """The one-file starter's --capture/--opentrack-port options survive forwarding."""
        import shramko_goggles_link as launcher
        argv = ['--capture', 'nativewindow', '--fps', '90', '--opentrack-port', '0',
                '--fps-overlay', '--unknown', 'x']
        self.assertEqual(launcher.forward_stream_args(argv),
                         ['--capture', 'nativewindow', '--fps', '90', '--opentrack-port', '0',
                          '--fps-overlay'])

    def test_native_window_args_match_codex_window_starter(self):
        """No headtrack/keyframe/quiet in the native window path."""
        import shramko_goggles_link as launcher
        argv = ['--capture', 'nativewindow', '--fps', '60', '--mbit', '20', '--opentrack-port', '0']
        self.assertEqual(launcher.stream_args_for(argv),
                         ['--source', 'desktop'] + argv)
        desktop = launcher.stream_args_for(['--capture', 'avfoundation'])
        self.assertIn('--headtrack', desktop)
        self.assertIn('--keyframe-seconds', desktop)

    @unittest.skipUnless(sys.platform == 'darwin', 'macOS only')
    def test_mac_defaults(self):
        self.assertEqual(eyepiece_pc.CAPTURES, ['avfoundation', 'screencapturekit', 'nativewindow'])
        self.assertEqual(eyepiece_pc.ENCODERS[0], 'libx264')  # verified path first
        self.assertIn('h264_videotoolbox', eyepiece_pc.ENCODERS)


class UninstallTests(unittest.TestCase):
    """The macOS uninstaller ported from upstream 1.3.0, checked without goggles."""

    def test_vendor_mount_accepts_both_forms(self):
        import deploy_goggles3 as deploy
        self.assertEqual(deploy._vendor_mount('/dev/block/sda1 on /vendor type ext4 (rw,seclabel)'),
                         ('/dev/block/sda1', 'rw,seclabel'))
        self.assertEqual(deploy._vendor_mount('/dev/block/sda1 /vendor ext4 ro 0 0'),
                         ('/dev/block/sda1', 'ro'))

    def test_model_gate_refuses_other_devices(self):
        import deploy_goggles3 as deploy

        class Adb:
            def shell(self, _cmd, **_kw):
                return 'e3t_zv901\n'

        with self.assertRaises(SystemExit):
            deploy.model_gate(Adb())

    def test_restore_enforcing_writes_once(self):
        import deploy_goggles3 as deploy

        class Adb:
            def __init__(self):
                self.permissive = True
                self.written = False
                self.restore_file = True
                self.commands = []

            def shell(self, cmd, **_kw):
                self.commands.append(cmd)
                if 'getenforce' in cmd:
                    return 'Permissive\n' if self.permissive else 'Enforcing\n'
                if cmd.startswith('cat /data/local/tmp/natartos_selinux.restore'):
                    return '0x17B6648 0x17B6649 0x01000000\n' if self.restore_file else ''
                if cmd.startswith('rm -f /data/local/tmp/natartos_selinux.restore'):
                    self.restore_file = False
                    return ''
                if cmd.startswith('busybox devmem 0x17B6649 8 0x01'):
                    self.written = True
                    self.permissive = False
                    return ''
                if cmd.startswith('busybox devmem 0x17B6648 32'):
                    return '0x01000000\n' if self.permissive else '0x01000100\n'
                if cmd.startswith('busybox devmem 0x17B6649 8'):
                    return '0x01\n' if self.written else '0x00\n'
                return ''

        adb = Adb()
        self.assertTrue(deploy.restore_enforcing(adb, log=lambda _s: None))
        self.assertEqual(sum(c.startswith('busybox devmem 0x17B6649 8 0x01') for c in adb.commands), 1)
        self.assertFalse(adb.restore_file)

    def test_restore_enforcing_is_read_only_when_already_enforcing(self):
        import deploy_goggles3 as deploy

        class Adb:
            def __init__(self):
                self.commands = []

            def shell(self, cmd, **_kw):
                self.commands.append(cmd)
                if 'getenforce' in cmd:
                    return 'Enforcing\n'
                return ''

        adb = Adb()
        self.assertTrue(deploy.restore_enforcing(adb, log=lambda _s: None))
        self.assertFalse(any('0x01' in c and 'devmem' in c for c in adb.commands))

    def test_uninstall_removes_files_and_restores_last(self):
        import deploy_goggles3 as deploy

        class Adb:
            def __init__(self):
                self.commands = []

            def shell(self, cmd, **_kw):
                self.commands.append(cmd)
                if cmd == 'getprop ro.product.device':
                    return 'e3t_zv902\n'
                if cmd == 'mount':
                    return '/dev/block/sda1 on /vendor type ext4 (rw)\n'
                return ''

        adb = Adb()
        order = []
        with mock.patch.object(deploy, 'stop_watchdog'), \
                mock.patch.object(deploy, 'restore_stock_ui', return_value=True), \
                mock.patch.object(deploy, 'vendor_readonly',
                                  side_effect=lambda *_a, **_k: order.append('ro') or True), \
                mock.patch.object(deploy, 'restore_enforcing',
                                  side_effect=lambda *_a, **_k: order.append('selinux') or True):
            self.assertTrue(deploy.uninstall(adb, log=lambda _s: None))
        self.assertEqual(order, ['ro', 'selinux'])
        self.assertIn('mount -o remount,rw /vendor', adb.commands)
        self.assertIn('rm -rf /vendor/natartos', adb.commands)
        tmp_rm = next(c for c in adb.commands if c.startswith('cd /data/local/tmp && rm -f'))
        self.assertNotIn('natartos_selinux.restore', tmp_rm)
        self.assertIn('eyepiece.lock', tmp_rm)
        self.assertIn('natartos_watchdog.sh', tmp_rm)
        data_rm = next(c for c in adb.commands if c.startswith('rm -f /data/.natartos_'))
        self.assertIn('/data/.natartos_bootcount', data_rm)
        self.assertIn('/data/.natartos_disabled', data_rm)
        self.assertIn('/data/.natartos_status', data_rm)
        left_check = next(c for c in adb.commands if c.startswith('ls -d /vendor/natartos'))
        self.assertIn('/data/.natartos_status', left_check)


class DeploySafetyTests(unittest.TestCase):
    """The install path's model gate, SELinux read-back and /vendor cleanup."""

    ADDR = 0x17E6888

    def _selinux_adb(self, mismatch=False):
        import deploy_goggles3 as deploy

        class Adb:
            def __init__(self):
                self.commands = []
                self.word = deploy.SELINUX_ENFORCING
                self.byte = 1

            def shell(self, cmd, **_kw):
                self.commands.append(cmd)
                if 'getenforce' in cmd:
                    return 'Permissive\n0\n' if self.byte == 0 else 'Enforcing\n1\n'
                if cmd.startswith('cat /data/local/tmp/natartos_selinux.restore'):
                    return ''
                if cmd.startswith('busybox devmem 0x17B6648 32'):
                    return ''
                if cmd.startswith('busybox devmem 0x17E6888 32'):
                    return '0x%08X\n' % self.word
                if cmd.startswith('busybox devmem 0x17E6889 8 0x00'):
                    if mismatch:
                        self.byte = 0x7F
                        self.word = 0x0100007F
                    else:
                        self.byte = 0
                        self.word = deploy.SELINUX_PERMISSIVE
                    return ''
                if cmd.startswith('busybox devmem 0x17E6889 8'):
                    return '0x%02X\n' % self.byte
                return ''

        return Adb()

    def test_selinux_reads_before_one_write_and_reads_back(self):
        import deploy_goggles3 as deploy
        adb = self._selinux_adb()
        self.assertTrue(deploy.selinux_permissive(adb, log=lambda _s: None))
        writes = [c for c in adb.commands if c.startswith('busybox devmem 0x17E6889 8 0x00')]
        self.assertEqual(len(writes), 1)
        self.assertTrue(any('natartos_selinux.restore' in c and c.startswith('echo') for c in adb.commands))

    def test_selinux_read_back_mismatch_aborts_without_second_write(self):
        import deploy_goggles3 as deploy
        adb = self._selinux_adb(mismatch=True)
        with self.assertRaises(deploy.SelinuxWriteMismatch):
            deploy.selinux_permissive(adb, log=lambda _s: None)
        writes = [c for c in adb.commands if c.startswith('busybox devmem 0x17E6889 8 0x00')]
        self.assertEqual(len(writes), 1)
        self.assertIn('rm -f /data/local/tmp/natartos_selinux.restore', adb.commands)

    def test_deploy_refuses_other_model_before_any_write(self):
        import deploy_goggles3 as deploy

        class Adb:
            def __init__(self):
                self.commands = []

            def shell(self, cmd, **_kw):
                self.commands.append(cmd)
                return 'e3t_zv901\n' if cmd == 'getprop ro.product.device' else ''

        adb = Adb()
        with self.assertRaises(SystemExit):
            deploy.deploy(adb, log=lambda _s: None)
        self.assertFalse(any('remount,rw' in c or 'devmem' in c for c in adb.commands))

    def test_deploy_remounts_vendor_ro_and_cleans_up_on_push_failure(self):
        import deploy_goggles3 as deploy

        class Adb:
            def __init__(self):
                self.shell = mock.Mock(return_value='')
                self.push = mock.Mock(side_effect=RuntimeError('push failed'))
                self.forward = mock.Mock()

        adb = Adb()
        with mock.patch.object(deploy, 'model_gate'), \
                mock.patch.object(deploy, 'vendor_gate'), \
                mock.patch.object(deploy, 'selinux_permissive', return_value=True), \
                mock.patch.object(deploy, 'restore_stock_ui', return_value=True) as stock, \
                mock.patch.object(deploy, 'vendor_readonly', return_value=True) as ro, \
                mock.patch.object(deploy, 'restore_enforcing', return_value=True) as enforcing:
            with self.assertRaises(RuntimeError):
                deploy.deploy(adb, log=lambda _s: None)
        self.assertGreaterEqual(ro.call_count, 2)      # inner finally + failed-deploy cleanup
        stock.assert_called()
        enforcing.assert_called()

    def test_restore_enforcing_handles_cache_lag(self):
        import deploy_goggles3 as deploy

        class Adb:
            def __init__(self):
                self.commands = []
                self.byte = 0

            def shell(self, cmd, **_kw):
                self.commands.append(cmd)
                if 'getenforce' in cmd:
                    return 'Enforcing\n1\n'          # kernel cache still says enforcing
                if cmd.startswith('cat /data/local/tmp/natartos_selinux.restore'):
                    return '0x17E6888 0x17E6889 0x01000000\n'
                if cmd.startswith('busybox devmem 0x17E6888 32'):
                    return '0x01000000\n' if self.byte == 0 else '0x01000100\n'
                if cmd.startswith('busybox devmem 0x17E6889 8 0x01'):
                    self.byte = 1
                    return ''
                if cmd.startswith('busybox devmem 0x17E6889 8'):
                    return '0x%02X\n' % self.byte
                return ''

        adb = Adb()
        self.assertTrue(deploy.restore_enforcing(adb, log=lambda _s: None))
        self.assertEqual(adb.byte, 1)
        self.assertEqual(sum(c.startswith('busybox devmem 0x17E6889 8 0x01') for c in adb.commands), 1)


if __name__ == '__main__':
    unittest.main()
