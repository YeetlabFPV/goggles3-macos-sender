"""Build ONE double-clickable macOS file from this repo.

    python3 scripts/make_standalone.py /path/to/Goggles-3-Stream.command

The result embeds the Python sources (sender + USB/ADB orchestrator + launcher)
and the on-goggles Eyepiece receiver binaries in a base64 tarball. On first run
the file extracts them to ~/Library/Application Support/Goggles3MacSender/app.
The settings file lives next to the app so edits survive an update of the file.

ffmpeg, adb, libusb and pyusb are still prerequisites on the friend's Mac; the
launcher reports exactly what is missing.
"""
import base64
import hashlib
import io
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {'.git', 'work', '__pycache__', '.pytest_cache'}

TEMPLATE = r'''#!/bin/zsh
set -eu

app="$HOME/Library/Application Support/Goggles3MacSender/app"
config="$HOME/Library/Application Support/Goggles3MacSender"
settings="$config/Goggles-3-Einstellungen.txt"
sha="__SHA__"

if ! command -v python3 >/dev/null 2>&1; then
  print -u2 'Python 3 fehlt. Bitte zuerst Python 3 installieren.'
  exit 1
fi
python_bin=$(command -v python3)

tmp=$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/goggles3.XXXXXX")
trap '/bin/rm -rf "$tmp"' EXIT INT TERM

if [[ ! -f "$app/.payload-sha256" ]] || [[ "$(/bin/cat "$app/.payload-sha256")" != "$sha" ]]; then
  cat > "$tmp/payload.b64" <<'__GOGGLES_PAYLOAD__'
__PAYLOAD__
__GOGGLES_PAYLOAD__
  /usr/bin/base64 -D -i "$tmp/payload.b64" -o "$tmp/payload.tgz"
  /bin/mkdir -p "$app"
  /usr/bin/tar -xzf "$tmp/payload.tgz" -C "$app"
  printf '%s' "$sha" > "$app/.payload-sha256"
fi

for arg in "$@"; do
  if [[ "$arg" == --selfcheck || "$arg" == --version ]]; then
    exec "$python_bin" -Bu "$app/shramko_goggles_link.py" "$@"
  fi
done

if [[ ! -f "$settings" ]]; then
  /bin/mkdir -p "$config"
  /bin/cp "$app/Goggles-3-Einstellungen.txt" "$settings"
fi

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
  print -u2 "Ungültige Bildrate FPS=$fps in $settings."
  exit 1
fi
if [[ ! "$mbit" == <-> ]] || (( mbit < 1 || mbit > 100 )); then
  print -u2 "Ungültige Bitrate MBIT=$mbit in $settings."
  exit 1
fi
if [[ "$show_fps" != 0 && "$show_fps" != 1 ]]; then
  print -u2 "Bitte SHOW_FPS in $settings auf 0 oder 1 setzen."
  exit 1
fi

print 'Goggles 3 · Mac-Bildschirm · '"$fps"' fps · '"$mbit"' Mbit/s'
print 'Einstellungen: '"$settings"
print 'Brille per Datenkabel verbinden. Der Empfänger wird eingerichtet; READY bedeutet Bild da.'
print 'Zum Beenden Ctrl+C drücken.'
print ''

args=(--fps "$fps" --mbit "$mbit")
if [[ "$show_fps" == 1 ]]; then
  args+=(--fps-overlay)
fi
exec "$python_bin" -Bu "$app/shramko_goggles_link.py" "${args[@]}" "$@"
'''


def main():
    out = Path(sys.argv[1]).expanduser().resolve() if len(sys.argv) > 1 else ROOT / 'Goggles-3-Stream-Einzeln.command'
    out.parent.mkdir(parents=True, exist_ok=True)

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w:gz') as tar:
        for path in sorted(ROOT.rglob('*')):
            rel = path.relative_to(ROOT)
            if (any(p in SKIP_DIRS for p in rel.parts) or path.name.startswith('.DS_Store')
                    or path.name == 'Goggles-3-Stream-Einzeln.command'):
                continue
            tar.add(path, arcname=str(rel))
    data = buf.getvalue()
    digest = hashlib.sha256(data).hexdigest()
    encoded = base64.b64encode(data).decode('ascii')
    wrapped = '\n'.join(encoded[i:i + 76] for i in range(0, len(encoded), 76))

    script = TEMPLATE.replace('__SHA__', digest).replace('__PAYLOAD__', wrapped)
    out.write_text(script, encoding='utf-8')
    out.chmod(0o755)
    print('wrote %s (%d bytes, payload %d bytes, sha256 %s)'
          % (out, out.stat().st_size, len(data), digest[:16]))


if __name__ == '__main__':
    main()
