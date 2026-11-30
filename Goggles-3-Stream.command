#!/bin/zsh
set -eu

settings="${0:A:h}/Goggles-3-Einstellungen.txt"
if [[ ! -r "$settings" ]]; then
  print -u2 "Die Einstellungsdatei fehlt: $settings"
  exit 1
fi

read_setting() {
  /usr/bin/awk -F= -v key="$1" '$1 ~ "^[[:space:]]*" key "[[:space:]]*$" {
    gsub(/[[:space:]]/, "", $2)
    value=$2
  } END {print value}' "$settings"
}

FPS=$(read_setting FPS)
MBIT=$(read_setting MBIT)
SHOW_FPS=$(read_setting SHOW_FPS)
FPS=${FPS:-60}
MBIT=${MBIT:-20}
if [[ "$FPS" != 30 && "$FPS" != 50 && "$FPS" != 60 && "$FPS" != 70 ]]; then
  print -u2 'Bitte FPS auf 30, 50, 60 oder 70 setzen.'
  exit 1
fi
if [[ "$MBIT" != <1-100> ]]; then
  print -u2 'Bitte MBIT auf eine ganze Zahl von 1 bis 100 setzen.'
  exit 1
fi
if [[ "$SHOW_FPS" != 0 && "$SHOW_FPS" != 1 ]]; then
  print -u2 'Bitte setze SHOW_FPS in Goggles-3-Einstellungen.txt auf 0 oder 1.'
  exit 1
fi

sender="${0:A:h}/eyepiece-pc/eyepiece_pc.py"
if [[ ! -f "$sender" ]]; then
  print -u2 "Der Mac-Sender fehlt unter $sender."
  exit 1
fi

if ! /usr/bin/nc -z -G 1 127.0.0.1 42420 2>/dev/null; then
  print -u2 'Der Eyepiece-Empfänger ist nicht erreichbar (Port 42420).'
  exit 1
fi

print "Goggles 3 · Mac-Bildschirm · $FPS fps · $MBIT Mbit/s"
print 'Zum Beenden Ctrl+C drücken.'
args=(--source desktop --fps "$FPS" --mbit "$MBIT")
if [[ "$SHOW_FPS" == 1 ]]; then
  args+=(--fps-overlay)
fi
exec python3 -Bu "$sender" "${args[@]}"
