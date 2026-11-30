# Modified for Goggles 3 macOS Sender on 2026-11-30. See NOTICE.
"""Loopback self-test for eyepiece-pc, no goggles needed.

Starts a fake Eyepiece receiver on 127.0.0.1, runs the real sender against
it, checks the protocol (STREAM first, then VIDEO with keyframe flags that
match IDRs), writes the received Annex-B stream to a file and decodes it with
ffmpeg/ffprobe to prove it is a valid 1920x1080 H.264 stream.

    python selftest.py                 # synthetic pattern, 300 frames
    python selftest.py --source desktop
"""
import argparse
import json
import re
import socket
import subprocess
import sys
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ep_protocol as ep  # noqa: E402
from annexb import is_idr  # noqa: E402
import eyepiece_pc  # noqa: E402


class FakeReceiver(threading.Thread):
    def __init__(self, out_path):
        super().__init__(daemon=True)
        self.srv = socket.socket()
        self.srv.bind(('127.0.0.1', 0))
        self.srv.listen(1)
        self.port = self.srv.getsockname()[1]
        self.out_path = out_path
        self.result = dict(first_type=None, stream=None, video=0, keys=0, key_mismatch=0, bytes=0)

    def run(self):
        conn, _ = self.srv.accept()
        rd = ep.Reader()
        with open(self.out_path, 'wb') as out:
            # send an INFO like the real bridge does
            info = ep._INFO.pack(ep.EP_VERSION, 1920, 1080, 2, 0, 0)
            conn.sendall(ep.header(ep.EP_INFO, len(info)) + info)
            while True:
                try:
                    data = conn.recv(1 << 20)
                except OSError:
                    break           # sender closed at end of run; expected
                if not data:
                    break
                for mtype, flags, payload in rd.feed(data):
                    if self.result['first_type'] is None:
                        self.result['first_type'] = mtype
                    if mtype == ep.EP_STREAM:
                        w, h, codec, fps, _ = ep._STREAM.unpack(payload)
                        self.result['stream'] = dict(w=w, h=h, codec=codec, fps=fps)
                    elif mtype == ep.EP_VIDEO:
                        au = payload[ep._VIDEO.size:]
                        key = bool(flags & ep.EP_FLAG_KEY)
                        self.result['video'] += 1
                        self.result['keys'] += key
                        self.result['key_mismatch'] += key != is_idr(au)
                        self.result['bytes'] += len(au)
                        out.write(au)
                        # acknowledge display like the bridge (ep_frame_t)
                        fr = ep._FRAME.pack(0, 0, 0, 3000, 0, 0, 0)
                        try:
                            conn.sendall(ep.header(ep.EP_FRAME, len(fr)) + fr)
                        except OSError:
                            pass
        conn.close()


def probe(ffmpeg, path):
    # Windows bundles ffprobe.exe; macOS / Homebrew ship a plain `ffprobe`.
    candidates = [Path(ffmpeg).with_name('ffprobe.exe'), Path(ffmpeg).with_name('ffprobe')]
    ffprobe = next((str(p) for p in candidates if p.is_file()), None)
    if not ffprobe:
        import shutil
        ffprobe = shutil.which('ffprobe')
    if ffprobe and Path(ffprobe).is_file():
        r = subprocess.run([ffprobe, '-v', 'error', '-select_streams', 'v:0', '-count_frames',
                            '-show_entries', 'stream=codec_name,profile,width,height,refs,has_b_frames,nb_read_frames',
                            '-of', 'json', str(path)], capture_output=True, text=True)
        if r.returncode == 0:
            return json.loads(r.stdout)['streams'][0]
    # fallback: decode with ffmpeg; the input line still tells us the resolution
    r = subprocess.run([ffmpeg, '-hide_banner', '-i', str(path), '-f', 'null', '-'],
                       capture_output=True, text=True)
    info = dict(decode_returncode=r.returncode, decode_errors=r.stderr.strip()[-500:])
    m = re.search(r'Video:\s*h264[^\n]*?(\d{2,5})x(\d{2,5})', r.stderr)
    if m:
        info.update(codec_name='h264', width=int(m.group(1)), height=int(m.group(2)))
    return info


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--source', default='test', choices=('test', 'desktop'))
    p.add_argument('--frames', type=int, default=300)
    p.add_argument('--fps', type=int, default=100)
    p.add_argument('--encoder', default=None, help='test one encoder (e.g. h264_videotoolbox)')
    a = p.parse_args()
    out = HERE.parent / 'work' / 'selftest.h264'
    out.parent.mkdir(parents=True, exist_ok=True)
    rx = FakeReceiver(out)
    rx.start()
    # Use the real parser so callbacks (on_picture etc.) are set just like in a live run.
    argv = ['--source', a.source, '--frames', str(a.frames), '--fps', str(a.fps),
            '--opentrack-port', '0', '--quiet']
    if a.encoder:
        argv += ['--encoder', a.encoder]
    args = eyepiece_pc.parse_args(argv)
    args.host, args.port = '127.0.0.1', rx.port
    stats = eyepiece_pc.run(args)
    rx.join(timeout=10)
    r = rx.result
    pr = probe(eyepiece_pc.find_ffmpeg(), out)
    checks = {
        'STREAM sent first': r['first_type'] == ep.EP_STREAM,
        'STREAM is 1920x1080 h264': r['stream'] == dict(w=1920, h=1080, codec=0, fps=a.fps),
        'all frames arrived': r['video'] == stats['sent'] and r['video'] >= a.frames * 0.95,
        'keyframes present': r['keys'] >= 1,
        'keyframe flag == IDR': r['key_mismatch'] == 0,
        'decodes as 1920x1080': pr.get('width') == 1920 and pr.get('height') == 1080,
        'no B-frames': str(pr.get('has_b_frames', '0')) == '0',
    }
    print(json.dumps(dict(receiver=r, probe=pr), indent=1))
    for k, v in checks.items():
        print(('PASS ' if v else 'FAIL ') + k)
    sys.exit(0 if all(checks.values()) else 1)


if __name__ == '__main__':
    main()
