"""Wrap the PyInstaller executable into ONE double-clickable macOS starter.

    python3 scripts/make_noinstall.py dist/Goggles-3-Stream outputs/Goggles-3-Stream-Komplett.command

The .command contains Python, ffmpeg, adb, libusb, the compiled window-capture
helper and the receiver for the goggles. Settings are placed next to the
.command itself, so friends can edit them without hunting in ~/Library.
A ZIP with the executable bit intact is built alongside it.
"""
import base64
import hashlib
import io
import os
import stat
import subprocess
import sys
import tarfile
from pathlib import Path

TEMPLATE = r'''#!/bin/zsh
set -eu

app="$HOME/Library/Application Support/Goggles3Komplett/app"
config="$HOME/Library/Application Support/Goggles3Komplett"
binary="$app/Goggles-3-Stream"
sha="__SHA__"

tmp=$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/goggles3komplett.XXXXXX")
trap '/bin/rm -rf "$tmp"' EXIT INT TERM

if [[ ! -f "$binary" ]] || [[ "$(cat "$app/.payload-sha256" 2>/dev/null || true)" != "$sha" ]]; then
  cat > "$tmp/payload.b64" <<'__GOGGLES_PAYLOAD__'
__PAYLOAD__
__GOGGLES_PAYLOAD__
  /usr/bin/base64 -D -i "$tmp/payload.b64" -o "$tmp/payload.tgz"
  /bin/mkdir -p "$app"
  /usr/bin/tar -xzf "$tmp/payload.tgz" -C "$app"
  /bin/chmod +x "$binary"
  printf '%s' "$sha" > "$app/.payload-sha256"
fi

# Einstellungen direkt neben dieser Datei - leicht zu finden und zu ändern.
settings="${0:A:h}/Goggles-3-Einstellungen.txt"
if [[ ! -f "$settings" ]]; then
  if ! /bin/cp "$app/Goggles-3-Einstellungen.txt" "$settings" 2>/dev/null; then
    /bin/mkdir -p "$config"
    settings="$config/Goggles-3-Einstellungen.txt"
    [[ -f "$settings" ]] || /bin/cp "$app/Goggles-3-Einstellungen.txt" "$settings"
  fi
fi

for arg in "$@"; do
  if [[ "$arg" == --selfcheck || "$arg" == --version || "$arg" == --uninstall ]]; then
    exec "$binary" "$@"
  fi
done

read_setting() {
  /usr/bin/awk -F= -v key="$1" '
    $1 ~ "^[[:space:]]*" key "[[:space:]]*$" {
      value = $2
      gsub(/[[:space:]]/, "", value)
      print value
    }' "$settings" | /usr/bin/tail -1
}

modus=$(read_setting MODUS)
fps=$(read_setting FPS)
mbit=$(read_setting MBIT)
show_fps=$(read_setting SHOW_FPS)
modus=${modus:-fenster}
fps=${fps:-70}
mbit=${mbit:-20}
show_fps=${show_fps:-0}

if [[ "$modus" != fenster && "$modus" != bildschirm ]]; then
  print -u2 "Ungültiger MODUS=$modus in $settings (fenster oder bildschirm)."
  exit 1
fi
if [[ ! "$fps" == <-> ]] || [[ "$fps" != 30 && "$fps" != 50 && "$fps" != 60 && "$fps" != 70 && "$fps" != 90 ]]; then
  print -u2 "Ungültige Bildrate FPS=$fps in $settings (erlaubt: 30, 50, 60, 70, 90)."
  exit 1
fi
if [[ ! "$mbit" == <-> ]] || (( mbit < 1 || mbit > 60 )); then
  print -u2 "Ungültige Bitrate MBIT=$mbit in $settings (erlaubt: 1 bis 60)."
  exit 1
fi
if [[ "$show_fps" != 0 && "$show_fps" != 1 ]]; then
  print -u2 "Bitte SHOW_FPS in $settings auf 0 oder 1 setzen."
  exit 1
fi

print "Goggles 3 · Mac · $modus · $fps fps · $mbit Mbit/s"
print "Einstellungen: $settings"
if [[ "$modus" == fenster ]]; then
  print 'Nach dem Start das gewünschte Fenster in der macOS-Fensterauswahl anklicken.'
else
  print 'Es wird der ganze Mac-Bildschirm übertragen.'
fi
print 'Brille per Datenkabel verbinden. READY bedeutet: Bild da.'
print 'Zum Beenden Ctrl+C drücken.'
print ''

args=(--fps "$fps" --mbit "$mbit")
if [[ "$show_fps" == 1 ]]; then
  args+=(--fps-overlay)
fi
if [[ "$modus" == fenster ]]; then
  args+=(--capture nativewindow --opentrack-port 0)
else
  args+=(--capture avfoundation)
fi
exec "$binary" "${args[@]}" "$@"
'''


def main():
    exe = Path(sys.argv[1]).expanduser().resolve() if len(sys.argv) > 1 else None
    out = Path(sys.argv[2]).expanduser().resolve() if len(sys.argv) > 2 else Path.cwd() / 'Goggles-3-Stream-Komplett.command'
    root = Path(__file__).resolve().parents[1]
    settings = root / 'Goggles-3-Einstellungen.txt'
    if exe is None or not exe.is_file():
        raise SystemExit('usage: make_noinstall.py <built-executable> [output.command]')
    if not settings.is_file():
        raise SystemExit('missing %s' % settings)

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w:gz') as tar:
        tar.add(settings, arcname='Goggles-3-Einstellungen.txt')
        info = tar.gettarinfo(str(exe), arcname='Goggles-3-Stream')
        info.mode = stat.S_IMODE(exe.stat().st_mode) | stat.S_IXUSR
        with open(exe, 'rb') as fh:
            tar.addfile(info, fh)

    data = buf.getvalue()
    digest = hashlib.sha256(data).hexdigest()
    encoded = base64.b64encode(data).decode('ascii')
    wrapped = '\n'.join(encoded[i:i + 76] for i in range(0, len(encoded), 76))
    script = TEMPLATE.replace('__SHA__', digest).replace('__PAYLOAD__', wrapped)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(script, encoding='utf-8')
    out.chmod(0o755)

    # A browser download of a .command strips the executable bit; a ZIP keeps it.
    zip_path = out.with_suffix('.zip')
    if zip_path.exists():
        zip_path.unlink()
    subprocess.run(['/usr/bin/zip', '-q', '-j', str(zip_path), str(out), str(settings)], check=True)
    print('wrote %s (%d bytes)' % (out, out.stat().st_size))
    print('wrote %s (%d bytes)' % (zip_path, zip_path.stat().st_size))
    print('payload sha256 %s' % digest[:16])


if __name__ == '__main__':
    main()
