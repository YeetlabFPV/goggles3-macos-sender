#!/bin/zsh
set -eu

root="${0:A:h:h}"
cd "$root"

tools="$root/work/macos-tools"
for tool in ffmpeg adb libusb-1.0.0.dylib; do
  if [[ ! -f "$tools/$tool" ]]; then
    print -u2 "Fehlt: $tools/$tool"
    print -u2 "Bitte ffmpeg, adb und libusb-1.0.0.dylib (arm64) in work/macos-tools/ legen."
    print -u2 "libusb braucht: install_name_tool -id '@loader_path/libusb-1.0.0.dylib' $tools/libusb-1.0.0.dylib"
    exit 1
  fi
done

if ! python3 -m PyInstaller --version >/dev/null 2>&1; then
  print -u2 'PyInstaller fehlt: python3 -m pip install --user pyinstaller'
  exit 1
fi

print 'Baue dependency-freies macOS-Paket ...'
python3 -m PyInstaller --noconfirm --clean packaging/macos_onefile.spec

mkdir -p "$root/outputs"
python3 scripts/make_noinstall.py \
  "$root/dist/Goggles-3-Stream" \
  "$root/outputs/Goggles-3-Stream-Komplett.command"

# A ZIP keeps the executable bit, which a direct browser download of the
# .command often strips (macOS then says "no access rights").
/usr/bin/zip -q -j -FS \
  "$root/outputs/Goggles-3-Stream-Komplett.zip" \
  "$root/outputs/Goggles-3-Stream-Komplett.command"

ls -lh "$root/outputs/Goggles-3-Stream-Komplett.command" "$root/outputs/Goggles-3-Stream-Komplett.zip"
