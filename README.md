# Goggles 3 macOS Sender

An experimental macOS desktop sender for an **already running Eyepiece receiver**. Tested on Apple Silicon with DJI Goggles 3 at 1920 × 1080 and 70 fps. The sender can fall back to 60 or 30 fps.

## Requirements and use

1. Install Python 3 and FFmpeg with AVFoundation, libx264 and drawtext. Make them available on PATH.
2. Connect the goggles and make sure your existing Eyepiece receiver is reachable at TCP port 42420 on `127.0.0.1`. The sender assumes this endpoint is available.
3. Grant Screen Recording permission to the Terminal app in macOS System Settings, then restart Terminal if prompted.
4. Open `Goggles-3-Stream.command` from the repository folder. Press **Ctrl+C** in its Terminal window to stop. You can also launch it with `zsh ./Goggles-3-Stream.command`.

Edit `Goggles-3-Einstellungen.txt` and restart the sender to change the overlay. Set `SHOW_FPS=1` to show the measured receiver FPS in the lower left or `SHOW_FPS=0` to hide it.

For an offline test, run `python3 eyepiece-pc/selftest.py --source test --frames 120 --fps 60`. This uses a local test receiver and does not need the goggles.

## Attribution and licence

Based on **Shramko Goggles Link** by **Andrii Shramko**. Please cite the upstream project as described in its citation metadata. The pinned source, contributor credits and third-party licensing information are in [NOTICE](NOTICE), [THIRD_PARTY.md](THIRD_PARTY.md) and [UPSTREAM-CITATION.cff](UPSTREAM-CITATION.cff). The sender is distributed under [GNU AGPL v3.0 or later](LICENSE), with the original notices preserved. FFmpeg runs as a separate program.

[Original project by Andrii Shramko](https://github.com/AndriiShramko/shramko-goggles-link/tree/25d4814e80b6a32687510c8e8169590e16fd8a15)

## Use at your own risk

Experimental software, provided as is without warranty. See sections 15 and 16 of [LICENSE](LICENSE) for the disclaimer of warranty and limitation of liability. Use it for simulator and desktop testing on the ground. DJI is a trademark of its owner. This independent project is unaffiliated with DJI.
