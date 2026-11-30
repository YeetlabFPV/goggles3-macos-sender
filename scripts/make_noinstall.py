"""Wrap the PyInstaller executable into ONE double-clickable macOS .command.

    python3 scripts/make_noinstall.py dist/Goggles-3-Stream /path/to/Goggles-3-Stream-Komplett.command

The result contains Python, ffmpeg, adb, libusb, the receiver binaries and the
launcher. On first run it extracts its payload to
~/Library/Application Support/Goggles3Komplett/app. Settings live next to it in
Goggles-3-Einstellungen.txt and survive an update of the file.
"""
import base64
import hashlib
import io
import os
import stat
import sys
import tarfile
from pathlib import Path

TEMPLATE = r'''#!/bin/zsh
set -eu

app="$HOME/Library/Application Support/Goggles3Komplett/app"
config="$HOME/Library/Application Support/Goggles3Komplett"
settings="$config/Goggles-3-Einstellungen.txt"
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

if [[ ! -f "$settings" ]]; then
  /bin/mkdir -p "$config"
  /bin/cp "$app/Goggles-3-Einstellungen.txt" "$settings"
fi

for arg in "$@"; do
  if [[ "$arg" == --selfcheck || "$arg" == --version ]]; then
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

fps=$(read_setting FPS)
mbit=$(read_setting MBIT)
show_fps=$(read_setting SHOW_FPS)
fps=${fps:-60}
mbit=${mbit:-20}
show_fps=${show_fps:-0}

if [[ ! "$fps" == <-> ]] || [[ "$fps" != 30 && "$fps" != 50 && "$fps" != 60 && "$fps" != 70 && "$fps" != 75 && "$fps" != 90 && "$fps" != 100 && "$fps" != 120 ]]; then
  print -u2 "Ungültige Bildrate FPS=$fps in $settings (erlaubt: 30, 50, 60, 70, 75, 90, 100, 120)."
  exit 1
fi
if [[ ! "$mbit" == <-> ]] || (( mbit < 1 || mbit > 100 )); then
  print -u2 "Ungültige Bitrate MBIT=$mbit in $settings (erlaubt: 1 bis 100)."
  exit 1
fi
if [[ "$show_fps" != 0 && "$show_fps" != 1 ]]; then
  print -u2 "Bitte SHOW_FPS in $settings auf 0 oder 1 setzen."
  exit 1
fi

print "Goggles 3 · Mac-Bildschirm · $fps fps · $mbit Mbit/s"
print "Einstellungen: $settings"
print 'Brille per Datenkabel verbinden. Der Empfänger wird eingerichtet; READY bedeutet Bild da.'
print 'Zum Beenden Ctrl+C drücken.'
print ''

args=(--fps "$fps" --mbit "$mbit")
if [[ "$show_fps" == 1 ]]; then
  args+=(--fps-overlay)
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
    print('wrote %s (%d bytes, payload %d bytes, sha256 %s)'
          % (out, out.stat().st_size, len(data), digest[:16]))


if __name__ == '__main__':
    main()
