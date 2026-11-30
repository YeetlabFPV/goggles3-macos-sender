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


if __name__ == '__main__':
    unittest.main()
