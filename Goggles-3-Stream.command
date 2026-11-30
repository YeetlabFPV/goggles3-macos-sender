#!/bin/zsh
set -eu

settings="${0:A:h}/Goggles-3-Einstellungen.txt"
if [[ ! -r "$settings" ]]; then
  print -u2 "Die Einstellungsdatei fehlt: $settings"
  exit 1
fi

SHOW_FPS=$(/usr/bin/awk -F= '/^[[:space:]]*SHOW_FPS[[:space:]]*=/ {
  gsub(/[[:space:]]/, "", $2)
  print $2
}' "$settings")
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

print 'Goggles 3 · Mac-Bildschirm · 70 fps'
print 'Zum Beenden Ctrl+C drücken.'
args=(--source desktop --fps 70)
if [[ "$SHOW_FPS" == 1 ]]; then
  args+=(--fps-overlay)
fi
exec python3 -Bu "$sender" "${args[@]}"
