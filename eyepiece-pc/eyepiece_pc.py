# Modified for Goggles 3 macOS Sender on 2026-11-30. See NOTICE.
"""eyepiece-pc: stream a desktop (Windows or macOS) into DJI Goggles 3.

Screen capture -> H.264 1080p -> Annex-B access units -> Eyepiece protocol over TCP
(adb-forwarded to the goggles). Head pose coming back is forwarded to opentrack (UDP 4242).

It works on any PC, not only on the one it was written on:
  - the encoder is picked by trying them for real: on macOS software x264 (the
    setting verified on live goggles) then Apple VideoToolbox as an alternative;
    on Windows NVIDIA (h264_nvenc), AMD (h264_amf), Intel (h264_qsv), then x264;
  - the screen grabber is picked the same way: AVFoundation on macOS,
    Desktop Duplication (ddagrab) then GDI on Windows;
  - a choice only counts once the goggles report frames on their display; if they do not,
    the next encoder is tried;
  - when the capture stops (resolution change, a game taking the screen, the lock screen)
    the stream is started again instead of ending.

Usage:
    python eyepiece_pc.py                      # desktop -> 127.0.0.1:42420
    python eyepiece_pc.py --source test        # synthetic moving pattern
    python eyepiece_pc.py --encoder libx264    # force the software encoder
    python eyepiece_pc.py --display 1          # second display on macOS (AVFoundation)

Part of Shramko Goggles Link (AGPL-3.0-or-later).
"""
import argparse
from collections import deque
from copy import copy
import os
import re
import select
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'orchestrator'))
import ep_protocol as ep  # noqa: E402
from annexb import AccessUnitSplitter, is_idr  # noqa: E402
from _paths import bundled_exe  # noqa: E402

WIDTH, HEIGHT = 1920, 1080
MACOS = sys.platform == 'darwin'

# Windows: hardware first, x264 last. On macOS x264 goes first: it is the
# setting proven on live goggles (including the Mac sender in THIRD_PARTY.md),
# while h264_videotoolbox adds latency and is offered as an alternative.
ENCODERS = (['libx264', 'h264_videotoolbox'] if MACOS else
            ['h264_nvenc', 'h264_amf', 'h264_qsv', 'libx264'])
ENCODER_NAMES = {'h264_videotoolbox': 'Apple VideoToolbox', 'h264_nvenc': 'NVIDIA', 'h264_amf': 'AMD',
                 'h264_qsv': 'Intel', 'libx264': 'processor (x264)'}
CAPTURES = ['avfoundation', 'screencapturekit', 'nativewindow'] if MACOS else ['ddagrab', 'gdigrab']
CAPTURE_IDLE_SECONDS = 10
AVFOUNDATION_FPS = [70, 60, 30]
SOFTWARE_FPS = 60          # x264 on the processor: 60 frames per second is what most PCs keep up with
FFMPEG_CANDIDATES = ([
    bundled_exe('ffmpeg'),            # frozen build: ffmpeg next to the app; None in dev
    os.environ.get('SHRAMKO_FFMPEG', ''),
    '/opt/homebrew/bin/ffmpeg',       # Homebrew, Apple Silicon
    '/usr/local/bin/ffmpeg',          # Homebrew, Intel
    os.path.expanduser('~/.local/bin/ffmpeg'),  # no-sudo install (docs/MACOS.md)
] if MACOS else [
    bundled_exe('ffmpeg.exe'),        # frozen build: ffmpeg.exe next to the app; None in dev
    os.environ.get('SHRAMKO_FFMPEG', ''),
    r'C:\Program Files\Shutter Encoder\Library\ffmpeg.exe',
    r'C:\ffmpeg\bin\ffmpeg.exe',
])
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


class StreamError(RuntimeError):
    """The stream could not be started with any encoder / grabber."""


class GogglesLost(RuntimeError):
    """The connection to the goggles ended (unplugged, switched off)."""


def find_ffmpeg(explicit=None):
    for c in [explicit] + FFMPEG_CANDIDATES:
        if c and Path(c).is_file() and Path(c).stat().st_size > 0:
            return str(Path(c))
    w = shutil.which('ffmpeg')
    if w and Path(w).stat().st_size > 0:
        return w
    raise SystemExit('ffmpeg not found; set SHRAMKO_FFMPEG')


def _encoder_args(encoder, fps, mbit, keyframe_s):
    """Encoder settings the goggles' hardware decoder accepts.

    1 reference frame, no B-frames, real IDRs on a fixed period (the receiver waits for an IDR
    before decoding), an access unit delimiter before each picture, constant bitrate, low latency.
    """
    bitrate = mbit * 1_000_000
    vbv = max(bitrate * 2 // fps, 200_000)
    period = fps * keyframe_s
    rate = ['-b:v', str(bitrate), '-maxrate', str(bitrate), '-bufsize', str(vbv)]
    gop = ['-g', str(period), '-force_key_frames', 'expr:not(mod(n,%d))' % period]
    if encoder == 'h264_nvenc':
        return (['-c:v', 'h264_nvenc', '-preset', 'p1', '-tune', 'ull', '-rc', 'cbr', '-zerolatency', '1',
                 '-delay', '0', '-profile:v', 'high', '-level:v', '5.1'] + rate +
                ['-bf', '0', '-refs', '1', '-forced-idr', '1', '-aud', '1'] + gop)
    if encoder == 'h264_amf':
        return (['-c:v', 'h264_amf', '-usage', 'ultralowlatency', '-quality', 'speed', '-rc', 'cbr',
                 '-latency', '1', '-profile:v', 'high', '-level', '5.1'] + rate +
                ['-bf', '0', '-refs', '1', '-forced_idr', '1', '-aud', '1', '-header_spacing', str(period)] + gop)
    if encoder == 'h264_qsv':
        return (['-c:v', 'h264_qsv', '-preset', 'veryfast', '-async_depth', '1', '-look_ahead', '0',
                 '-low_delay_brc', '1', '-profile:v', 'high'] + rate +
                ['-bf', '0', '-refs', '1', '-forced_idr', '1', '-aud', '1', '-idr_interval', '0'] + gop)
    if encoder == 'h264_videotoolbox':
        # VideoToolbox's own option names are -max_ref_frames (not -refs),
        # -realtime and -prio_speed. It has no x264-style -aud / -forced-idr:
        # the h264_metadata bitstream filter inserts the AUD the goggles' decoder
        # waits for, and -force_key_frames gives it real IDRs.
        return (['-c:v', 'h264_videotoolbox', '-profile:v', 'high', '-level:v', '5.1',
                 '-realtime', '1', '-prio_speed', '1'] + rate +
                ['-bf', '0', '-max_ref_frames', '1', '-g', str(period),
                 '-force_key_frames', 'expr:not(mod(n,%d))' % period,
                 '-bsf:v', 'h264_metadata=aud=insert'])
    if encoder == 'libx264':
        x264 = ('aud=1:keyint=%d:min-keyint=%d:scenecut=0:ref=1:bframes=0:nal-hrd=cbr:force-cfr=1:'
                'repeat-headers=1' % (period, period))
        return (['-c:v', 'libx264', '-preset', 'ultrafast', '-tune', 'zerolatency', '-pix_fmt', 'yuv420p',
                 '-profile:v', 'high', '-level:v', '5.1'] + rate + ['-x264-params', x264] + gop)
    raise ValueError('unknown encoder %r' % encoder)


def capture_size(capture):
    if capture == 'screencapturekit' and os.environ.get('SHRAMKO_WINDOW_720P') == '1':
        return 1280, 720
    return WIDTH, HEIGHT


def encoder_command(ffmpeg, source, fps, mbit, display, keyframe_s, frames=0,
                    encoder='h264_nvenc', capture='ddagrab', out='pipe:1', fps_overlay=None):
    """Full ffmpeg command: grab the screen, fit it into 1920x1080, encode, write raw H.264."""
    fit = ('scale=%d:%d:force_original_aspect_ratio=decrease:flags=fast_bilinear,'
           'pad=%d:%d:(ow-iw)/2:(oh-ih)/2,format=nv12' % (WIDTH, HEIGHT, WIDTH, HEIGHT))
    cmd = [ffmpeg, '-hide_banner', '-nostdin', '-loglevel', 'error']
    if source == 'test':
        cmd += ['-re', '-f', 'lavfi', '-i', 'testsrc2=size=%dx%d:rate=%d' % (WIDTH, HEIGHT, fps),
                '-vf', 'format=nv12']
    elif capture == 'gdigrab':
        cmd += ['-f', 'gdigrab', '-framerate', str(fps), '-draw_mouse', '1', '-i', 'desktop', '-vf', fit]
    elif capture == 'screencapturekit':
        width, height = capture_size(capture)
        cmd += ['-f', 'rawvideo', '-pixel_format', 'nv12', '-video_size', f'{width}x{height}',
                '-framerate', str(fps), '-i', 'pipe:0',
                '-vf', fit if (width, height) != (WIDTH, HEIGHT) else 'format=nv12']
    elif capture == 'avfoundation':
        # `display` is already the AVFoundation video-device index of a screen
        # (see avfoundation_screen_index); index 0 is usually the camera.
        # Screen Recording permission must be granted to the terminal / app.
        # Keep the encoder's constant picture cadence without filling gaps in
        # AVFoundation timestamps with duplicate frames after a capture stall.
        capture_clock = f'settb=expr=1/{fps},setpts=N'
        cmd += ['-f', 'avfoundation', '-framerate', str(fps), '-capture_cursor', '1',
                '-pixel_format', 'nv12', '-i', '%d:none' % display, '-vf', fit + ',' + capture_clock]
    else:
        cmd += ['-f', 'lavfi', '-i', 'ddagrab=output_idx=%d:framerate=%d:draw_mouse=1' % (display, fps),
                '-vf', 'hwdownload,format=bgra,' + fit]
    if fps_overlay:
        vf = cmd.index('-vf') + 1
        cmd[vf] += (',drawtext=fontfile=/System/Library/Fonts/Menlo.ttc'
                    f':textfile={fps_overlay}:reload={fps}:expansion=none'
                    ':fontsize=22:fontcolor=white@0.80:shadowcolor=black@0.85'
                    ':shadowx=1:shadowy=1:x=24:y=h-th-20')
    cmd += ['-r', str(fps), '-fps_mode', 'cfr', '-an'] + _encoder_args(encoder, fps, mbit, keyframe_s)
    cmd += ['-flush_packets', '1']
    if frames:
        cmd += ['-frames:v', str(frames)]
    if out == 'null':
        return cmd + ['-f', 'null', '-']
    return cmd + ['-f', 'h264', out]


def start_window_capture(capture, fps):
    if capture != 'screencapturekit':
        return None
    helper = os.environ.get('SHRAMKO_WINDOW_CAPTURE')
    if not helper:
        raise OSError('Set SHRAMKO_WINDOW_CAPTURE to the compiled window capture helper')
    _, height = capture_size(capture)
    return subprocess.Popen([helper, str(fps), f'{height}p'], stdout=subprocess.PIPE)


def stop_window_capture(proc):
    if proc is not None:
        proc.stdout.close()
        proc.kill()
        proc.wait()


def probe(ffmpeg, source, capture, encoder, fps, display):
    """Encode a few real frames with this grabber + encoder. Returns (ok, last error lines)."""
    cmd = encoder_command(ffmpeg, source, fps, 20, display, 1, frames=6, encoder=encoder, capture=capture,
                          out='null')
    if capture == 'screencapturekit':
        cmd[1:1] = ['-abort_on', 'empty_output']
    capture_proc = None
    try:
        capture_proc = start_window_capture(capture, fps)
        r = subprocess.run(cmd, stdin=capture_proc.stdout if capture_proc else None,
                           capture_output=True, timeout=25, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        return False, 'no frames within 25 s'
    except OSError as e:
        return False, str(e)
    finally:
        stop_window_capture(capture_proc)
    err = (r.stderr or b'').decode('utf-8', 'replace').strip()
    return r.returncode == 0, ' | '.join(err.splitlines()[-3:])


def parse_avfoundation_devices(text):
    """[(index, name)] from `ffmpeg -f avfoundation -list_devices true -i ""`."""
    devices, video = [], False
    for line in (text or '').splitlines():
        if 'AVFoundation video devices' in line:
            video = True
            continue
        if 'AVFoundation audio devices' in line:
            video = False
            continue
        if not video:
            continue
        match = re.search(r'\]\s*\[(\d+)\]\s*(.+?)\s*$', line)
        if match:
            devices.append((int(match.group(1)), match.group(2)))
    return devices


def avfoundation_screen_index(ffmpeg, display):
    """AVFoundation device index of screen number `display` (0 = first screen).

    macOS lists cameras first (index 0 is usually the FaceTime camera) and the
    screens as "Capture screen 0/1/...". Using `--display 0` directly would open
    the webcam, so the screen is always resolved by name.
    """
    r = subprocess.run([ffmpeg, '-hide_banner', '-f', 'avfoundation', '-list_devices', 'true',
                        '-i', ''], capture_output=True, text=True, timeout=20, creationflags=NO_WINDOW)
    screens = [(index, name) for index, name in parse_avfoundation_devices(r.stderr or r.stdout)
               if 'capture screen' in name.lower() or 'bildschirm' in name.lower()]
    if not screens:
        raise StreamError('macOS did not expose a screen to AVFoundation.\n'
                          '  Grant Screen Recording permission to your terminal / app in\n'
                          '  System Settings -> Privacy & Security -> Screen Recording, then restart it.')
    if not 0 <= display < len(screens):
        raise StreamError('screen %d requested, but this Mac exposes %d screen(s): %s'
                          % (display, len(screens), ', '.join(name for _i, name in screens)))
    return screens[display][0]


def fps_options(capture, requested):
    """Try the tested macOS rate first, with lower rates as fallbacks."""
    if capture != 'avfoundation':
        return [requested]
    if requested and requested <= max(AVFOUNDATION_FPS):
        return [requested] + [f for f in AVFOUNDATION_FPS if f < requested]
    return list(AVFOUNDATION_FPS)


def working_pipelines(ffmpeg, source, display, want_encoder=None, want_capture=None, fps_requested=0,
                      log=print):
    """Yield (capture, encoder, fps) triples that really produce frames, best first."""
    encoders = [want_encoder] if want_encoder else ENCODERS
    captures = [want_capture] if want_capture else CAPTURES[:1] if MACOS else CAPTURES
    if source == 'test':
        captures = ['test']
    capture_ok = False
    for capture in captures:
        capture_ok = False
        for encoder in encoders:
            default = SOFTWARE_FPS if encoder == 'libx264' else 100
            wanted = fps_requested or default
            for fps in fps_options(capture, fps_requested if capture == 'avfoundation' else wanted):
                ok, err = probe(ffmpeg, source, capture, encoder, fps, display)
                log('  try %-11s + %-18s @%3d fps: %s' % (
                    capture, encoder, fps, 'ok' if ok else 'no (%s)' % (err[:160] or 'failed')))
                if ok:
                    capture_ok = True
                    yield capture, encoder, fps
                    if capture != 'avfoundation':
                        break
        if capture_ok and not want_capture:
            return          # the first grabber that works is enough; the second is only a fallback


class OpentrackForwarder:
    """Send yaw/pitch/roll to opentrack's 'UDP over network' input (6 doubles)."""

    def __init__(self, port):
        self.addr = ('127.0.0.1', port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM) if port else None

    def send(self, pose):
        if self.sock:
            pkt = struct.pack('<6d', 0.0, 0.0, 0.0, pose['yaw'], pose['pitch'], pose['roll'])
            self.sock.sendto(pkt, self.addr)


def reader_loop(sock, stats, opentrack, stop, on_log):
    rd = ep.Reader()
    sock.settimeout(0.5)
    while not stop.is_set():
        try:
            data = sock.recv(65536)
        except socket.timeout:
            continue
        except OSError:
            break
        if not data:
            break
        for mtype, _flags, payload in rd.feed(data):
            if mtype == ep.EP_POSE:
                pose = ep.parse_pose(payload)
                stats['pose'] = pose
                opentrack.send(pose)
            elif mtype == ep.EP_FRAME:
                fr = ep.parse_frame(payload)
                stats['shown'] += 1
                stats['dropped'] = fr['dropped']
                stats['decode_us'] = fr['decode_us']
                if stats.get('timing_enabled'):
                    elapsed_us = int(time.monotonic() * 1e6) - fr['pts']
                    if 0 <= elapsed_us < 10_000_000:
                        stats['last_ack'] = (elapsed_us, fr['queue_depth'])
            elif mtype == ep.EP_INFO:
                stats['info'] = ep.parse_info(payload)
            elif mtype == ep.EP_LOG:
                line = payload.decode('utf-8', 'replace').rstrip()
                stats['goggles_log'].append(line)
                del stats['goggles_log'][:-200]
                if on_log:
                    on_log(line)
    stats['lost'] = True
    stop.set()


def session(args, ffmpeg, capture, encoder, fps):
    """One connection to the goggles with one grabber + encoder.

    Returns a dict: reason ('lost' = goggles gone, 'ended' = ffmpeg stopped, 'blind' = the
    goggles never displayed a frame), shown, sent, seconds, err.
    """
    try:
        sock = socket.create_connection((args.host, args.port), timeout=10)
    except OSError as e:
        raise GogglesLost('cannot reach the receiver in the goggles (%s)' % e)
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    sock.settimeout(None)
    stats = dict(sent=0, keys=0, bytes=0, shown=0, dropped=0, decode_us=0, pose=None, info=None,
                 goggles_log=[], lost=False)
    stop = threading.Event()
    result = dict(reason='ended', shown=0, sent=0, seconds=0.0, err='')
    proc = None
    capture_proc = None
    timing_enabled = capture == 'nativewindow' and os.environ.get('SHRAMKO_NATIVE_TIMING') == '1'
    stats['timing_enabled'] = timing_enabled
    native_stderr = None
    native_errors = deque(maxlen=12)
    overlay_dir = None
    overlay = None
    try:
        if getattr(args, 'fps_overlay', False):
            overlay_dir = tempfile.TemporaryDirectory(prefix='goggles-fps-', dir='/tmp')
            overlay = Path(overlay_dir.name) / 'fps.txt'
            overlay.write_text('-- fps', encoding='ascii')
        if capture == 'nativewindow':
            cmd = [os.environ['SHRAMKO_NATIVE_CAPTURE'], str(fps), str(args.mbit), str(args.frames)]
        else:
            cmd = encoder_command(ffmpeg, args.source, fps, args.mbit, args.display, args.keyframe_seconds,
                                  frames=args.frames, encoder=encoder, capture=capture, fps_overlay=overlay)
        sock.sendall(ep.stream_msg(WIDTH, HEIGHT, fps))
        if args.headtrack:
            sock.sendall(ep.ctrl_msg(ep.EP_OP_HEADTRACK, 1))
        opentrack = OpentrackForwarder(args.opentrack_port)
        t = threading.Thread(target=reader_loop, args=(sock, stats, opentrack, stop, args.on_goggles_log),
                             daemon=True)
        t.start()
        capture_proc = start_window_capture(capture, fps)
        encoder_env = None
        if capture == 'nativewindow' and overlay is not None:
            encoder_env = dict(os.environ, SHRAMKO_NATIVE_FPS_FILE=str(overlay))
        proc = subprocess.Popen(cmd, stdin=capture_proc.stdout if capture_proc else None, env=encoder_env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0,
                                creationflags=NO_WINDOW)
        if timing_enabled:
            def drain_native_stderr():
                for raw in proc.stderr:
                    line = raw.decode('utf-8', 'replace').rstrip()
                    if line.startswith('[timing] '):
                        args.on_stats(line)
                    else:
                        native_errors.append(line)

            native_stderr = threading.Thread(target=drain_native_stderr, daemon=True)
            native_stderr.start()
        splitter = AccessUnitSplitter()
        t0 = time.monotonic()
        last = t0
        last_shown = 0
        last_sent = 0
        last_frame_at = None
        frame_gaps_ms = []
        confirmed = False
        last_display_progress = t0
        displayed = 0
        choosing_window = capture == 'nativewindow' and os.environ.get('SHRAMKO_NATIVE_PICK_WINDOW') == '1'
        while not stop.is_set():
            idle_timeout = 90 if choosing_window else CAPTURE_IDLE_SECONDS
            if capture in ('avfoundation', 'screencapturekit', 'nativewindow') and not select.select(
                    [proc.stdout], [], [], idle_timeout)[0]:
                result['reason'] = 'capture_stalled'
                result['err'] = '%s produced no video data for %d s' % (capture, idle_timeout)
                break
            choosing_window = False
            chunk = proc.stdout.read(1 << 16)
            if not chunk:
                break
            for au in splitter.feed(chunk):
                key = is_idr(au)
                frame_at = time.monotonic()
                if timing_enabled and last_frame_at is not None:
                    frame_gaps_ms.append((frame_at - last_frame_at) * 1000)
                last_frame_at = frame_at
                sock.sendall(ep.video_msg(au, int(frame_at * 1e6), key))
                stats['sent'] += 1
                stats['keys'] += key
                stats['bytes'] += len(au)
            now = time.monotonic()
            if not confirmed and stats['shown'] >= 30:
                confirmed = True
                args.on_picture(capture, encoder, fps, stats)
            if stats['shown'] != displayed:
                displayed = stats['shown']
                last_display_progress = now
            elif confirmed and now - last_display_progress >= CAPTURE_IDLE_SECONDS:
                result['reason'] = 'display_stalled'
                result['err'] = 'the receiver stopped confirming displayed frames'
                break
            if not confirmed and now - t0 > args.blind_seconds and stats['sent'] > fps * 3:
                result['reason'] = 'blind'
                break
            if now - last >= 3:
                dt = now - last
                if overlay is not None:
                    shown = stats['shown']
                    update = overlay.with_suffix('.tmp')
                    update.write_text(f'{(shown - last_shown) / dt:.0f} fps', encoding='ascii')
                    update.replace(overlay)
                    last_shown = shown
                line = ("send %5.1f fps | %5.1f Mbit/s | keys %d | shown %d dropped %d decode %dus"
                        % ((stats['sent'] - last_sent) / dt, stats['bytes'] * 8 / dt / 1e6, stats['keys'],
                           stats['shown'], stats['dropped'], stats['decode_us']))
                ack = stats.get('last_ack')
                if timing_enabled and ack:
                    elapsed_us, queue_depth = ack
                    line += ' | send->ack %.1f ms | receiver queue %d' % (elapsed_us / 1000, queue_depth)
                if frame_gaps_ms:
                    longest_gap = max(frame_gaps_ms)
                    long_gaps = sum(gap >= 25 for gap in frame_gaps_ms)
                    line += ' | longest send gap %.1f ms | gaps >=25 ms: %d' % (longest_gap, long_gaps)
                    frame_gaps_ms.clear()
                args.on_stats(line)
                stats['bytes'] = 0
                last_sent = stats['sent']
                last = now
    except OSError as e:
        stats['lost'] = True
        result['err'] = str(e)
    finally:
        result['seconds'] = time.monotonic() - (locals().get('t0') or time.monotonic())
        if proc is not None:
            if capture == 'nativewindow' and result['reason'] == 'ended':
                try:
                    proc.wait(timeout=0.25)
                except subprocess.TimeoutExpired:
                    pass
            if proc.poll() is None:
                proc.kill()
            try:
                if native_stderr is not None:
                    native_stderr.join(timeout=1)
                    error_tail = '\n'.join(list(native_errors))[-800:]
                else:
                    error_tail = proc.stderr.read().decode('utf-8', 'replace').strip()[-800:]
                result['err'] = (result['err'] + ' ' + error_tail).strip()
            except OSError:
                pass
            if capture == 'nativewindow' and proc.poll() == 130:
                result['reason'] = 'cancelled'
        stop_window_capture(capture_proc)
        if overlay_dir is not None:
            overlay_dir.cleanup()
        stop.set()
        try:
            sock.close()
        except OSError:
            pass
    result['shown'], result['sent'] = stats['shown'], stats['sent']
    result['goggles_log'] = stats['goggles_log'][-12:]
    if stats['lost'] and result['reason'] not in ('blind', 'display_stalled', 'cancelled'):
        result['reason'] = 'lost'
    return result


def run(args, log=print):
    """Keep the picture in the goggles: pick a working pipeline, restart it when capture stops."""
    if args.capture == 'nativewindow':
        if not os.environ.get('SHRAMKO_NATIVE_CAPTURE'):
            raise StreamError('SHRAMKO_NATIVE_CAPTURE must point to the native capture helper')
        if args.source != 'desktop':
            raise StreamError('nativewindow supports desktop streaming only')
        ffmpeg = None
    else:
        ffmpeg = find_ffmpeg(args.ffmpeg)
    if MACOS and args.source != 'test' and (not args.capture or args.capture == 'avfoundation'):
        requested = args.display
        args = copy(args)
        args.display = avfoundation_screen_index(ffmpeg, requested)
        log('Screen %d -> AVFoundation video device %d.' % (requested, args.display))
    log('Choosing how to grab and encode the screen on this computer...')
    if args.capture == 'nativewindow':
        pipelines = [('nativewindow', 'h264_videotoolbox', args.fps or 60)]
    else:
        pipelines = working_pipelines(ffmpeg, args.source, args.display, args.encoder, args.capture,
                                      fps_requested=args.fps, log=log)
    total = dict(sent=0, shown=0, sessions=0)
    tried = []
    last_capture_error = ''
    for capture, encoder, fps in pipelines:
        tried.append('%s+%s@%d' % (capture, encoder, fps))
        log('Streaming with %s (%s), %d frames per second.' % (ENCODER_NAMES.get(encoder, encoder), capture, fps))
        quick_fails = 0
        while True:
            r = session(args, ffmpeg, capture, encoder, fps)
            total['sent'] += r['sent']
            total['shown'] += r['shown']
            total['sessions'] += 1
            if r['reason'] == 'cancelled':
                log('Fensterauswahl abgebrochen.')
                return total
            if args.frames:
                if capture == 'nativewindow' and not r['shown']:
                    raise StreamError('Native window test displayed no frames (%s)' % (r['err'] or r['reason']))
                return total
            if r['reason'] == 'lost':
                raise GogglesLost('the goggles stopped answering (%s)' % (r['err'][:200] or 'connection closed'))
            if r['reason'] == 'blind':
                log('The goggles received %d frames but showed none with this encoder - trying the next one.'
                    % r['sent'])
                for line in r['goggles_log'][-4:]:
                    log('  [goggles] ' + line)
                break
            if r['reason'] in ('capture_stalled', 'display_stalled'):
                last_capture_error = r['err']
                quick_fails += 1
                log('Video stream stalled (%s).' % last_capture_error)
                if quick_fails >= 2:
                    log('Trying the next capture settings.')
                    break
                log('Restarting screen capture.')
                continue
            # ffmpeg stopped by itself
            if r['shown'] >= 30:
                quick_fails = 0
                log('Screen capture stopped (%s). Starting it again...'
                    % ((r['err'].splitlines() or ['no message'])[-1][:160]))
            else:
                quick_fails += 1
                log('Capture ended after %d frames (%s).' % (r['sent'], r['err'][-300:] or 'no message'))
                if quick_fails >= 3:
                    break
            time.sleep(1.0)
    detail = ' Last capture error: %s.' % last_capture_error if last_capture_error else ''
    raise StreamError('could not get a picture into the goggles with any encoder (tried: %s).%s'
                      % (', '.join(tried) or 'none worked on this computer', detail))


def utf8_line_output():
    """Print any text (the goggles' log has arrows and such) and flush each line."""
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding='utf-8', errors='replace', line_buffering=True)
        except Exception:  # noqa: BLE001 - not a TextIOWrapper (embedded console, a tee, etc.)
            pass


def parse_args(argv=None):
    p = argparse.ArgumentParser(description='Stream a computer screen into DJI Goggles 3 (Eyepiece).')
    p.add_argument('--host', default='127.0.0.1')
    p.add_argument('--port', type=int, default=ep.EP_PORT)
    p.add_argument('--source', choices=('desktop', 'test'), default='desktop')
    p.add_argument('--display', type=int, default=0,
                   help='screen number on macOS (0 = first screen; never a camera), '
                        'monitor index for ddagrab on Windows')
    p.add_argument('--fps', type=int, default=0, choices=(0, 30, 50, 60, 70, 75, 90, 100, 120),
                   help='0 = automatic (60-100 on a hardware encoder, 60 on the processor; '
                        'AVFoundation tries 70, 60, then 30)')
    p.add_argument('--mbit', type=int, default=40)
    p.add_argument('--keyframe-seconds', type=int, default=1)
    p.add_argument('--frames', type=int, default=0, help='stop after N frames (testing)')
    p.add_argument('--headtrack', action='store_true', help='ask goggles for head pose')
    p.add_argument('--opentrack-port', type=int, default=4242, help='0 disables')
    p.add_argument('--encoder', choices=ENCODERS, default=os.environ.get('SHRAMKO_ENCODER') or None,
                   help='force one encoder instead of trying them in order')
    p.add_argument('--capture', choices=CAPTURES, default=os.environ.get('SHRAMKO_CAPTURE') or None,
                   help='force one screen grabber')
    p.add_argument('--blind-seconds', type=float, default=10.0,
                   help='give up on an encoder when the goggles show nothing for this long')
    if MACOS:
        p.add_argument('--fps-overlay', action='store_true', help='show receiver FPS in the video')
    p.add_argument('--ffmpeg')
    p.add_argument('--quiet', action='store_true')
    args = p.parse_args(argv)
    args.on_stats = print
    args.on_goggles_log = None if args.quiet else (lambda line: print('[goggles]', line))
    args.on_picture = lambda capture, encoder, fps, stats: print(
        'PICTURE IN GOGGLES: %d frames displayed (%s + %s, %d fps)' % (stats['shown'], capture, encoder, fps))
    return args


def main(argv=None):
    utf8_line_output()
    args = parse_args(argv)
    try:
        total = run(args)
    except KeyboardInterrupt:
        print('Stream stopped.')
        return
    print('done: sent %d frames, goggles displayed %d' % (total['sent'], total['shown']))


if __name__ == '__main__':
    main()
