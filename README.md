# Goggles 3 macOS Sender — one-file starter

> **This is a macOS port of the Windows version created by [Andrii Shramko](https://github.com/AndriiShramko/shramko-goggles-link).**  
> If you want the **Windows version**, please use the original repository: **[AndriiShramko/shramko-goggles-link](https://github.com/AndriiShramko/shramko-goggles-link)**.

Streams a selected Mac window (or the whole desktop) in Full HD (1920 × 1080) to **DJI Goggles 3**. The single file sets up everything by itself: USB detection, temporary service mode, installation of the Eyepiece receiver on the goggles, ADB port forwarding and the video stream. The receive path is Codex' new window capture with ScreenCaptureKit and Apple's H.264 hardware encoder.

## The file to share

Download **`outputs/Goggles-3-Stream-Komplett.zip` (~28 MB)**, unzip it and double-click `Goggles-3-Stream-Komplett.command`. Use the ZIP: a direct browser download of a `.command` often loses its executable bit (`chmod +x <file>` fixes that if it happens).

Everything a friend needs is included — no installation, no Homebrew, no sudo, no Xcode:

- Python 3 with PyUSB and libusb
- `adb` and FFmpeg (only needed for desktop mode)
- the precompiled native window capture helper (ScreenCaptureKit + VideoToolbox)
- the sender code and the receiver binaries for the goggles

On first launch the file unpacks itself to `~/Library/Application Support/Goggles3Komplett/app`. **The settings file sits right next to the starter** and is kept when the starter is updated.

Requirements on the Mac: **Apple Silicon**, macOS 14 or newer for window mode (macOS 12+ for desktop mode), and the one-time **Screen Recording** permission for the terminal. If macOS quarantines the file: right-click → Open, or run `xattr -d com.apple.quarantine <file>`.

### If the goggles are not detected

Try **different USB cables** before anything else. Many USB-C cables are charge-only or provide data only unreliably. For the setup used here, only a **USB-C to USB-A cable together with a USB-A to USB-C adapter** worked reliably. Also make sure the goggles were restarted **with the cable already connected**.

```sh
./Goggles-3-Stream-Komplett.command --selfcheck   # everything included? USB, receiver, helper
./Goggles-3-Stream-Komplett.command --version
```

To stop: press **Ctrl+C** in the terminal window. The goggles stay in service mode until they are switched off.

## Uninstall

The uninstaller from the original Windows version 1.3.0 is included. Connect the goggles by data cable, open Terminal in the folder and run:

```sh
./Goggles-3-Stream-Komplett.command --uninstall
```

It stops the receiver, brings DJI's own screen back, removes the receiver files from the goggles, sets `/vendor` read-only again and puts SELinux back to enforcing. Afterwards switch the goggles off and on: service mode and root only last until power-off. The Mac itself needs no driver change, so there is nothing to undo on the computer.

## Settings

`Goggles-3-Einstellungen.txt` next to the starter:

| Key | Meaning |
| --- | --- |
| `MODUS` | `fenster` = selected window (default, Codex' working path); `bildschirm` = whole Mac desktop |
| `FPS` | 30, 50, 60, 70 or 90 (default 70) |
| `MBIT` | Bitrate 1–60 Mbit/s (default 20) |
| `SHOW_FPS` | 1 = show measured receiver FPS in the bottom-left corner, 0 = off (default 0) |

Restart the starter after changing settings. In window mode macOS shows a window picker after launch — click the window you want to stream.

## Game setup

Play games in **windowed fullscreen** mode at **1920 × 1080**. This gives the capture helper a clean 16:9 window at the target resolution and avoids scaling artefacts or a black picture when exclusive fullscreen switches display modes.

## Troubleshooting

- **Goggles not detected:** check the data cable. If the goggles were already on before the cable was plugged in, restart them with the cable connected.
- **`READY` does not appear:** run `--selfcheck`, check the Screen Recording permission for the terminal and restart the terminal afterwards.
- **Port 42420 missing:** the starter sets up forwarding itself. If it has to be done manually (only one ADB device): `adb -d forward --no-rebind tcp:42420 tcp:42420`, check with `adb forward --list`. With several devices, use `-s SERIAL`.
- **Grey picture:** set `SHOW_FPS=1`. If the numbers keep increasing, the stream arrives; then check the mode/window selection.

## Sender only

If a receiver is already running on `127.0.0.1:42420`, the repository starter [Goggles-3-Spielfenster.command](Goggles-3-Spielfenster.command) can be used on its own. It compiles [Goggles-3-Native-Aufnahme.swift](Goggles-3-Native-Aufnahme.swift) at launch (Xcode Command Line Tools required) and does not need FFmpeg.

```sh
./Goggles-3-Spielfenster.command --fps 90 --mbit 20 --show-fps
```

| Option | Meaning |
| --- | --- |
| `--fps 60\|70\|90` | Target frame rate. Default is 60 fps. |
| `--mbit 1–60` | Target average bitrate in Mbit/s. Default is 20. |
| `--show-fps` | Show the measured receiver FPS in the bottom-left corner. Off by default. |
| `--diagnose` | Print extra capture, encoding and send measurements. Off by default. |
| `--help` | Show available options. |

Build the one-file bundle with `bash scripts/build_macos_bundle.sh` (PyInstaller; `ffmpeg`, `adb` and `libusb` are placed in `work/macos-tools/` locally). The goggles receiver comes from [goggles-mods/dist](goggles-mods/dist) and was built from the sources.

## Credits and license

**Original Windows version:** [Shramko Goggles Link](https://github.com/AndriiShramko/shramko-goggles-link), created by **[Andrii Shramko](https://github.com/AndriiShramko)**. This project is a macOS port of that work. **If you are on Windows, use the original repository:** [AndriiShramko/shramko-goggles-link](https://github.com/AndriiShramko/shramko-goggles-link).

Published under [GNU AGPL v3 or later](LICENSE). Author attributions, third-party projects and citation details are in [NOTICE](NOTICE), [THIRD_PARTY.md](THIRD_PARTY.md) and [UPSTREAM-CITATION.cff](UPSTREAM-CITATION.cff).

Experimental software. Use at your own risk and without warranty. See sections 15 and 16 of the license. This project is independent of DJI.
