#!/bin/zsh
set -eu

dir="${0:A:h}"
launcher="$dir/shramko_goggles_link.py"
settings="$dir/Goggles-3-Einstellungen.txt"

if [[ ! -x /usr/bin/python3 ]] && ! command -v python3 >/dev/null 2>&1; then
  print -u2 'Python 3 fehlt. Bitte Python 3 installieren und danach diese Startdatei erneut öffnen.'
  exit 1
fi
python_bin=$(command -v python3 || print /usr/bin/python3)

if [[ ! -f "$launcher" ]]; then
  print -u2 "Der Starter fehlt: $launcher"
  exit 1
fi

# '--selfcheck' und '--version' direkt an den Starter durchreichen.
for arg in "$@"; do
  if [[ "$arg" == --selfcheck || "$arg" == --version ]]; then
    exec "$python_bin" -Bu "$launcher" "$@"
  fi
done

if [[ ! -r "$settings" ]]; then
  print -u2 "Die Einstellungsdatei fehlt: $settings"
  exit 1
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

print 'Goggles 3 · Mac-Bildschirm · '"$fps"' fps · '"$mbit"' Mbit/s'
print 'Brille per Datenkabel verbinden. Der Empfänger wird eingerichtet; READY bedeutet Bild da.'
print 'Zum Beenden Ctrl+C drücken.'
print ''

args=(--fps "$fps" --mbit "$mbit")
if [[ "$show_fps" == 1 ]]; then
  args+=(--fps-overlay)
fi
exec "$python_bin" -Bu "$launcher" "${args[@]}" "$@"
