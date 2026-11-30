# Goggles 3 macOS Sender

Überträgt ein ausgewähltes Mac-Spielfenster in Full HD (1920 × 1080) an einen bereits laufenden Eyepiece-Empfänger. ScreenCaptureKit liefert die Bilder direkt an Apples H.264-Hardware-Encoder.

## Starten

Benötigt macOS 14 oder neuer, Python 3 und die Xcode Command Line Tools mit `swiftc`. Der Eyepiece-Empfänger muss bereits über `127.0.0.1:42420` erreichbar sein.

1. Repository lokal klonen und [Goggles-3-Spielfenster.command](Goggles-3-Spielfenster.command) doppelklicken.
2. Das gewünschte Fenster in der macOS-Fensterauswahl auswählen.
3. Mit **Ctrl+C** im Terminal beenden.

Der Starter kompiliert die Swift-Hilfsdatei beim Start. Die Dateien im Repository-Ordner müssen zusammenbleiben. Für diesen Aufnahmepfad wird FFmpeg nicht benötigt.

## Parameter

```sh
./Goggles-3-Spielfenster.command --fps 90 --mbit 20 --show-fps
```

| Parameter | Funktion |
| --- | --- |
| `--fps 60\|70\|90` | Zielbildrate. Standard ist 60 fps. |
| `--mbit 1–60` | Ziel für die durchschnittliche Video-Bitrate in Mbit/s. Standard ist 20. |
| `--show-fps` | Blendet unten links die gemessene Bildrate der von der Brille bestätigten Frames ein. Standardmässig aus. |
| `--diagnose` | Zeigt zusätzliche Messwerte für Aufnahme, Kodierung und Versand. Standardmässig aus. |
| `--help` | Zeigt die verfügbaren Parameter. |

## Wenn Port 42420 nicht erreichbar ist

Bei laufendem Empfänger kann die ADB-Portweiterleitung fehlen. Wenn die Goggles das einzige USB-ADB-Gerät sind, lässt sie sich mit `adb -d forward --no-rebind tcp:42420 tcp:42420` wiederherstellen. Mit `adb forward --list` lässt sich die Regel prüfen. Bei mehreren Geräten die Goggles mit `adb -s SERIAL` auswählen.

## Credits und Lizenz

Basiert auf [Shramko Goggles Link](https://github.com/AndriiShramko/shramko-goggles-link) von Andrii Shramko. Veröffentlicht unter [GNU AGPL v3 oder neuer](LICENSE). Die Hinweise zu Urhebern, Drittprojekten und Zitierung stehen in [NOTICE](NOTICE), [THIRD_PARTY.md](THIRD_PARTY.md) und [UPSTREAM-CITATION.cff](UPSTREAM-CITATION.cff).

Experimentelle Software. Nutzung auf eigene Gefahr und ohne Gewährleistung. Siehe Abschnitte 15 und 16 der Lizenz. Dieses Projekt ist unabhängig von DJI.
