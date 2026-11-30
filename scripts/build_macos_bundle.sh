#!/bin/zsh
set -eu

root="${0:A:h:h}"
cd "$root"

tools="$root/work/macos-tools"
mkdir -p "$tools"

for tool in ffmpeg adb libusb-1.0.0.dylib; do
  if [[ ! -f "$tools/$tool" ]]; then
    print -u2 "Fehlt: $tools/$tool"
    print -u2 'Bitte ffmpeg, adb und libusb-1.0.0.dylib (arm64) dort bereitstellen.'
    print -u2 "libusb: install_name_tool -id '@loader_path/libusb-1.0.0.dylib' $tools/libusb-1.0.0.dylib"
    exit 1
  fi
done

if ! python3 -m PyInstaller --version >/dev/null 2>&1; then
  print -u2 'PyInstaller fehlt: python3 -m pip install --user pyinstaller'
  exit 1
fi

# Codex' Fensteraufnahme wird einmalig kompiliert und liegt danach in der
# Startdatei dabei - Freunde brauchen kein Xcode und keinen Swift-Compiler.
print 'Kompiliere die native Fensteraufnahme ...'
/usr/bin/swiftc -O -parse-as-library \
  "$root/Goggles-3-Native-Aufnahme.swift" -o "$tools/native-capture"
/bin/chmod +x "$tools/native-capture"

print 'Baue dependency-freies macOS-Paket ...'
python3 -m PyInstaller --noconfirm --clean packaging/macos_onefile.spec

mkdir -p "$root/outputs"
python3 scripts/make_noinstall.py \
  "$root/dist/Goggles-3-Stream" \
  "$root/outputs/Goggles-3-Stream-Komplett.command"

ls -lh "$root/outputs/Goggles-3-Stream-Komplett.command" \
      "$root/outputs/Goggles-3-Stream-Komplett.zip"
