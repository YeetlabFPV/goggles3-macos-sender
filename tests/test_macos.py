"""Offline checks for the macOS port (no goggles, no ffmpeg run needed).

    python3 -m unittest discover -s tests -v

The encoder/AVFoundation tests build the real ffmpeg command lines; the PnP
tests feed system_profiler-shaped JSON to the macOS helper.
"""
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT / 'eyepiece-pc', ROOT / 'orchestrator', ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import eyepiece_pc  # noqa: E402
import goggles_usb  # noqa: E402
import macos_pnp  # noqa: E402


class LinkReadTests(unittest.TestCase):
    def _link(self, error):
        class FakeDev:
            def read(self, *_a, **_kw):
                raise error
        return goggles_usb.Libusb0Link(FakeDev(), 4, 0x04, 0x85, 'libusb-1.0')

    def test_macos_timeout_is_an_empty_read(self):
        """PyUSB on macOS: errno 60 / 'Operation timed out' means no data, not a dead device."""
        import usb.core
        err = usb.core.USBError('Operation timed out', -116, 60)
        self.assertEqual(self._link(err).read(), b'')

    def test_windows_timeout_is_an_empty_read(self):
        import usb.core
        err = usb.core.USBError('Operation timed out', -116, 110)
        self.assertEqual(self._link(err).read(), b'')

    def test_other_usb_error_is_still_gone(self):
        import usb.core
        with self.assertRaises(goggles_usb.UsbGone):
            self._link(usb.core.USBError(5, 'Input/output error')).read()


class BackendTests(unittest.TestCase):
    def test_local_libusb_path_reaches_pyusb(self):
        """PyUSB calls find_library(name); our callback must return the path, not the name."""
        seen = {}

        class FakeBackend:
            pass

        def fake_get_backend(find_library=None):
            seen['path'] = find_library('usb-1.0') if find_library else None
            return FakeBackend() if seen['path'] else None

        with mock.patch('os.path.isfile', return_value=True), \
                mock.patch('usb.backend.libusb1.get_backend', side_effect=fake_get_backend):
            be = goggles_usb.libusb_backend()
        self.assertIsInstance(be, FakeBackend)
        self.assertEqual(seen['path'], os.path.expanduser('~/.local/lib/libusb-1.0.dylib'))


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

    @unittest.skipUnless(sys.platform == 'darwin', 'macOS only')
    def test_mac_defaults(self):
        self.assertEqual(eyepiece_pc.CAPTURES, ['avfoundation', 'screencapturekit', 'nativewindow'])
        self.assertEqual(eyepiece_pc.ENCODERS[0], 'libx264')  # verified path first
        self.assertIn('h264_videotoolbox', eyepiece_pc.ENCODERS)


class PnpTests(unittest.TestCase):
    def test_usb_kind(self):
        self.assertEqual(macos_pnp.usb_kind('DJI Goggles 3'), 'goggles')
        self.assertEqual(macos_pnp.usb_kind('DJI Avata 2'), 'other')
        self.assertEqual(macos_pnp.usb_kind('Some hub'), 'unknown')

    def test_profiler_json(self):
        raw = {'SPUSBDataType': [{
            '_name': 'USB 3.1 Bus',
            'devices': [{'_name': 'DJI Goggles 3', 'vendor_id': '0x2ca3', 'product_id': '0x0020',
                         'location_id': '0x01100000', 'serial_number': '12345'}],
        }]}
        nodes = macos_pnp._profiler_devices(json.dumps(raw))
        self.assertEqual(len(nodes), 1)
        self.assertEqual((nodes[0]['vid'], nodes[0]['pid']), (0x2CA3, 0x0020))
        group = macos_pnp.list_goggles(nodes)
        self.assertEqual(macos_pnp.goggles_name(group), 'DJI Goggles 3')

    def test_modes(self):
        self.assertEqual(macos_pnp.mode([]), 'absent')
        self.assertEqual(macos_pnp.mode([{'mi': 4, 'cls': 'FF/43/01'}]), 'stock')
        self.assertEqual(macos_pnp.mode([{'mi': 2, 'cls': 'FF/42/01'}]), 'adb')

    @unittest.skipUnless(sys.platform == 'darwin', 'macOS only')
    def test_launcher_selects_macos_helper(self):
        import shramko_goggles_link as launcher
        self.assertIs(launcher.pnp_module(), macos_pnp)
        self.assertEqual(launcher.THIS, 'This Mac')

    def test_launcher_forwards_option_values(self):
        """--encoder/--fps/--display reach the sender with their values, not just the flag."""
        import shramko_goggles_link as launcher
        argv = ['--encoder', 'libx264', '--fps', '60', '--display', '1', '--fps-overlay',
                '--frames=300', '--capture', 'avfoundation', '--unknown', 'x']
        self.assertEqual(launcher.forward_stream_args(argv),
                         ['--encoder', 'libx264', '--fps', '60', '--display', '1', '--fps-overlay',
                          '--frames=300', '--capture', 'avfoundation'])


if __name__ == '__main__':
    unittest.main()
