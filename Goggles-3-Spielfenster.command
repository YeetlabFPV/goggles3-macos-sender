#!/bin/zsh
set -eu

source_dir="${0:A:h}"
fps=60
mbit=20
show_fps=0
unset SHRAMKO_NATIVE_TIMING
while (( $# )); do
  case "${1:l}" in
    --help|-h)
      print 'Goggles-3-Spielfenster.command [--fps 60|70|90] [--mbit 1-60] [--show-fps] [--diagnose]'
      print 'Standard: 60 fps, 20 Mbit/s. --show-fps zeigt die Empfänger-FPS unten links.'
      exit 0 ;;
    --show-fps) show_fps=1; shift; continue ;;
    --diagnose) export SHRAMKO_NATIVE_TIMING=1; shift; continue ;;
    --fps)
      case "${2:-}" in
        60|70|90) fps=$2 ;;
        *) print -u2 'Erlaubte Werte für --fps: 60, 70, 90.'; exit 1 ;;
      esac ;;
    --mbit)
      if [[ "${2:-}" != <1-60> ]]; then
        print -u2 'Bitte für --mbit eine ganze Zahl von 1 bis 60 angeben.'
        exit 1
      fi
      mbit=$2 ;;
    *) print -u2 "Unbekannte Option: $1"; exit 1 ;;
  esac
  shift 2
done
export SHRAMKO_NATIVE_PICK_WINDOW=1
sender="$source_dir/eyepiece-pc/eyepiece_pc.py"
if ! /usr/bin/nc -z -G 1 127.0.0.1 42420 2>/dev/null; then
  print -u2 'Der Eyepiece-Empfänger ist nicht erreichbar (Port 42420).'
  exit 1
fi

build_dir=$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/goggles-native.XXXXXX")
trap '/bin/rm -rf -- "$build_dir"' EXIT
export SHRAMKO_NATIVE_CAPTURE="$build_dir/native-capture"
/usr/bin/swiftc -O -parse-as-library "$source_dir/Goggles-3-Native-Aufnahme.swift" -o "$SHRAMKO_NATIVE_CAPTURE"

print "Wähle dein Spielfenster in der macOS-Fensterauswahl. Ziel: $fps fps bei $mbit Mbit/s."
print 'Zum Beenden Ctrl+C drücken.'
args=(--source desktop --capture nativewindow --fps "$fps" --mbit "$mbit" --opentrack-port 0)
if (( show_fps )); then
  args+=(--fps-overlay)
fi
python3 -Bu "$sender" "${args[@]}"
