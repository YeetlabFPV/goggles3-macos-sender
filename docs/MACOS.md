# macOS port (experimental)

Version 1.2.0 can be run from source on macOS 12+. The goggles side is unchanged: the same receiver is installed, the same Eyepiece protocol is spoken, and head tracking still goes to opentrack on UDP 4242. Only the Mac side of the USB and screen-capture code was added.

**Verified live on real DJI Goggles 3 on 2026-11-30** (firmware `01.00.0800`, macOS 26.3 arm64): model/firmware handshake, temporary service mode, receiver install, and the picture on the goggles at **60 fps, ~40 Mbit/s, ~3 ms decode**. The screen is resolved by name (`Capture screen 0`), never by blindly using device index 0 — that index is the FaceTime camera.

## 0. Komplettdatei ohne Installation

`outputs/Goggles-3-Stream-Komplett.zip` (~28 MB, Apple Silicon) enthält `Goggles-3-Stream-Komplett.command` mit korrektem Ausführungsrecht. Nach dem Entpacken mit dem eingebauten Archive Utility reicht ein Doppelklick; es wird nichts installiert. Die `.command` enthält Python 3, PyUSB, libusb, ffmpeg, adb, den Sender und den Empfänger für die Brille. Beim ersten Start entpackt sie sich nach `~/Library/Application Support/Goggles3Komplett/app`. Die Bildschirmaufnahme-Berechtigung für das Terminal muss trotzdem einmal erteilt werden (siehe Abschnitt 2). Bei Quarantäne: Rechtsklick → Öffnen oder `xattr -d com.apple.quarantine <Datei>`. Wurde die `.command` direkt per Browser geladen und meldet „keine Zugriffsrechte", hilft `chmod +x <Datei>`.

Build der Datei: `bash scripts/build_macos_bundle.sh` (PyInstaller; ffmpeg/adb/libusb liegen lokal in `work/macos-tools/`). Der Build ist mit `env -i HOME=<leer> PATH=/usr/bin:/bin` getestet: `--selfcheck` PASS und Live-Stream mit `READY`.

## 1. Prerequisites

With Homebrew (needs an admin password once):

```bash
brew install libusb ffmpeg adb
python3 -m pip install pyusb
```

Without Homebrew (no sudo needed) — this is what the port was developed with:

```bash
python3 -m pip install pyusb
# libusb 1.0.29, built into ~/.local:
curl -fsSLO https://github.com/libusb/libusb/releases/download/v1.0.29/libusb-1.0.29.tar.bz2
tar -xjf libusb-1.0.29.tar.bz2
cd libusb-1.0.29 && ./configure --prefix="$HOME/.local" --disable-static && make -j4 && make install
# a static ffmpeg with avfoundation/libx264/VideoToolbox goes to ~/.local/bin/ffmpeg
# platform-tools (adb) goes to ~/.local/share/android/platform-tools/adb:
curl -fsSL -o /tmp/platform-tools.zip https://dl.google.com/android/repository/platform-tools-latest-darwin.zip
unzip -q /tmp/platform-tools.zip -d "$HOME/.local/share/android"
```

All of these locations are searched automatically (Homebrew first, then `~/.local`). `ctypes.util.find_library()` does not look into a home directory, so `orchestrator/goggles_usb.py` passes the explicit dylib path to PyUSB. For other locations set `SHRAMKO_FFMPEG` / `SHRAMKO_ADB`.

No DJI software and no USB driver installation is needed: libusb-1.0 talks to the goggles through IOKit. Do not run the installer `.exe` on a Mac; run the Python launcher.

## 2. Screen Recording permission

macOS will not let a terminal (or a bundled app) read the display until permission is granted:

**System Settings → Privacy & Security → Screen Recording** → enable the Terminal / iTerm / app you run the launcher from, then restart that terminal.

Without it the AVFoundation probe fails with a capture error and the launcher tries the next encoder before reporting a stream error. The error is written to the log file.

## 3. Run

```bash
cd shramko-goggles-link
python3 shramko_goggles_link.py
python3 shramko_goggles_link.py --selfcheck
```

The program waits for the goggles, switches on service mode over USB, installs the receiver, starts the stream and only prints `READY` once the goggles report frames on their display. Press Ctrl+C or close the window to stop.

Useful options:

| Option | Meaning on macOS |
|---|---|
| `--encoder libx264` | proven path (default and first choice) |
| `--encoder h264_videotoolbox` | hardware encoder, lower CPU use; **verified live** (`READY`, ~58 fps, ~3 ms decode). Its rate control is not CBR, so a nearly static screen drops to ~1–2 Mbit/s (x264 stays near 40 Mbit/s). |
| `--display 1` | capture the second screen (screen number, not an AVFoundation index) |
| `--fps 60` | tried first; if the capture cannot deliver it, the program falls back to 30 |

The program runs `ffmpeg -f avfoundation -list_devices true -i ""` and picks the entry named `Capture screen N`; it never falls back to a camera. If no screen appears, it stops with a Screen Recording permission hint.

Logs go to `~/Library/Application Support/ShramkoGogglesLink/logs/`; remembered goggles names go to `~/Library/Application Support/ShramkoGogglesLink/seen-goggles.json`.

## 4. What changed in the code

| File | Change |
|---|---|
| `orchestrator/macos_pnp.py` | New. macOS counterpart of `winpnp.py`: USB inventory from `system_profiler SPUSBDataType -json`, interface numbers from PyUSB, mode detection (MI_04 = stock/DUML, MI_02 = adb), DJI Assistant cleanup, display info. |
| `orchestrator/goggles_usb.py` | Non-Windows path uses libusb-1.0 directly, with clear errors when PyUSB/libusb is missing or an interface is held. |
| `shramko_goggles_link.py` | Picks the platform helper; no WinUSB setup on macOS; Mac log path and messages; selfcheck reports the libusb backend. |
| `eyepiece-pc/eyepiece_pc.py` | AVFoundation capture (`-capture_cursor 1 -pixel_format nv12`), screen resolved by the `Capture screen N` name (index 0 is the camera), x264 first then VideoToolbox, `-bsf:v h264_metadata=aud=insert` for the AUD the goggles require, VideoToolbox options `-max_ref_frames 1 -realtime 1 -prio_speed 1`, realistic capture frame rates. |
| `orchestrator/deploy_goggles3.py` | Finds `adb` in Homebrew / Android SDK locations. |
| `eyepiece-pc/selftest.py` | Finds `ffprobe` (or falls back to ffmpeg with resolution parsing). |

Encoder settings still follow the strict rules in [ARCHITECTURE.md](ARCHITECTURE.md): 1920x1080, 1 reference frame, no B-frames, real IDRs, Annex-B with an access unit delimiter, low-latency bitrate. On macOS x264 is first because it is the setting used by the Mac sender referenced in `THIRD_PARTY.md`; VideoToolbox is offered as an alternative and has known extra latency.

## 5. Offline checks

```bash
python3 orchestrator/duml.py
python3 -m unittest discover -s tests -v
python3 eyepiece-pc/selftest.py --frames 300 --fps 60 --encoder libx264
python3 eyepiece-pc/selftest.py --frames 300 --fps 60 --encoder h264_videotoolbox
python3 shramko_goggles_link.py --selfcheck
```

The first four need no goggles. The last one reports missing tools if the prerequisites are not installed. On this development Mac (macOS 26.3, arm64) all four offline checks passed with a Homebrew-style ffmpeg build, including 1920x1080 decode, AUD-delimited access units and correct IDR flags for both encoders.

## 6. Live result and remaining checks

Live run on 2026-11-30 (Goggles 3 `01.00.0800`, macOS 26.3 arm64):

- `--selfcheck`: `PASS goggles on USB, mode: stock`, libusb backend `_LibUSB`.
- Handshake: `model='DJI Goggles 3'`, `device='zv902'`, `firmware='01.00.0800'`.
- Service mode, receiver install and `READY` all succeeded.
- Stream: `avfoundation + libx264 @ 60 fps`, ~59.6 fps, ~40 Mbit/s, decode ~3 ms, thousands of frames shown on the goggles.
- The screen is `AVFoundation video device 1` (`Capture screen 0`); device 0 is the FaceTime camera and is never selected.
- Successive screen frames captured with AVFoundation differ (24 frames over 8 s, all different hashes), so the picture is live, not a still.
- `scripts/roundtrip_frame.py libx264` pulled a decoded frame back from the goggles: hardware decoder `VC8000D H264 1920x1080`, 8 slices in the first frame, full test pattern.
- `--encoder h264_videotoolbox` also reached `READY` live: ~58 fps, ~3 ms decode, frames shown on the goggles. Because its rate control is not CBR, the bitrate falls to ~1–2 Mbit/s on a nearly static screen.

Still worth doing: DJI Assistant 2 for Mac can hold the interface; the program asks it to quit, but that path has not been tested on macOS.
