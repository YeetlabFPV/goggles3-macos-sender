# Goggles 3 macOS Sender — Komplettstarter

Überträgt ein ausgewähltes Mac-Fenster (oder den ganzen Bildschirm) in Full HD (1920 × 1080) an **DJI Goggles 3**. Die Komplettdatei richtet alles selbst ein: USB-Erkennung, temporärer Service-Modus, Installation des Eyepiece-Empfängers in der Brille, ADB-Portweiterleitung und Bildstream. Der Empfänger-Pfad ist Codex' neue Fensteraufnahme mit ScreenCaptureKit und Apples H.264-Hardware-Encoder.

## Die Datei zum Versenden

**`outputs/Goggles-3-Stream-Komplett.zip` (~28 MB)** herunterladen, entpacken und `Goggles-3-Stream-Komplett.command` doppelklicken. Das ZIP ist wichtig: ein direkter Browser-Download der `.command` verliert oft das Ausführungsrecht (`chmod +x <Datei>` hilft dann).

Enthalten ist **alles**, was Freunde brauchen — keine Installation, kein Homebrew, kein sudo, kein Xcode:

- Python 3 mit PyUSB und libusb
- `adb` und FFmpeg (nur für den Bildschirm-Modus)
- die vorkompilierte native Fensteraufnahme (ScreenCaptureKit + VideoToolbox)
- Sender-Code und die Empfänger-Binärdateien für die Brille

Beim ersten Start entpackt sich die Datei nach `~/Library/Application Support/Goggles3Komplett/app`. **Die Einstellungsdatei liegt direkt neben der Startdatei** und bleibt beim Aktualisieren erhalten.

Voraussetzungen auf dem Mac: **Apple Silicon**, macOS 14 oder neuer für den Fenster-Modus (macOS 12+ für den Bildschirm-Modus) und einmalig die Berechtigung **Bildschirmaufnahme** für das Terminal. Bei Quarantäne: Rechtsklick → Öffnen oder `xattr -d com.apple.quarantine <Datei>`.

```sh
./Goggles-3-Stream-Komplett.command --selfcheck   # alles drin? USB, Empfänger, Helfer
./Goggles-3-Stream-Komplett.command --version
```

Zum Beenden: **Ctrl+C** im Terminalfenster. Die Brille bleibt nach dem Beenden im Service-Modus; nach dem Ausschalten ist der Root wieder weg.

## Einstellungen

`Goggles-3-Einstellungen.txt` neben der Startdatei:

| Wert | Bedeutung |
| --- | --- |
| `MODUS` | `fenster` = ausgewähltes Fenster (Standard, Codex' neuer Pfad); `bildschirm` = ganzer Mac-Bildschirm |
| `FPS` | 30, 50, 60, 70 oder 90 (Standard 60) |
| `MBIT` | Bitrate 1–60 Mbit/s (Standard 20) |
| `SHOW_FPS` | 1 = gemessene Empfänger-FPS unten links im Bild, 0 = aus (Standard 0) |

Nach Ändern die Startdatei neu starten. Im Fenster-Modus erscheint nach dem Start die macOS-Fensterauswahl — dort das Spielfenster anklicken.

## Fehlersuche

- **Brille nicht sichtbar:** Datenkabel prüfen. Die Brille muss mit angeschlossenem Kabel neu gestartet werden, wenn sie vor dem Einstecken schon an war.
- **`READY` erscheint nicht:** `--selfcheck` ausführen; Bildschirmaufnahme-Berechtigung für das Terminal prüfen und das Terminal danach neu starten.
- **Port 42420 fehlt:** Der Starter richtet die Weiterleitung selbst ein. Falls manuell nötig (nur bei einem ADB-Gerät): `adb -d forward --no-rebind tcp:42420 tcp:42420`, mit `adb forward --list` prüfen. Bei mehreren Geräten `-s SERIAL` verwenden.
- **Graues Bild:** `SHOW_FPS=1` setzen. Laufen die eingeblendeten Zahlen weiter, kommt das Bild an; dann Modus/Fenster prüfen.

## Nur der Sender aus dem Repository

Wer bereits einen laufenden Empfänger auf `127.0.0.1:42420` hat, kann auch nur [Goggles-3-Spielfenster.command](Goggles-3-Spielfenster.command) aus dem Repository nutzen. Sie kompiliert [Goggles-3-Native-Aufnahme.swift](Goggles-3-Native-Aufnahme.swift) beim Start (Xcode Command Line Tools nötig) und braucht kein FFmpeg.

```sh
./Goggles-3-Spielfenster.command --fps 90 --mbit 20 --show-fps
```

| Parameter | Funktion |
| --- | --- |
| `--fps 60\|70\|90` | Zielbildrate. Standard ist 60 fps. |
| `--mbit 1–60` | Zielbitrate in Mbit/s. Standard ist 20. |
| `--show-fps` | Empfänger-FPS unten links einblenden. Standardmässig aus. |
| `--diagnose` | Zusätzliche Messwerte für Aufnahme, Kodierung und Versand. |
| `--help` | Verfügbare Parameter anzeigen. |

Die Komplettdatei wird gebaut mit `bash scripts/build_macos_bundle.sh` (PyInstaller; ffmpeg, adb und libusb liegen lokal in `work/macos-tools/`). Der Goggles-Empfänger stammt aus [goggles-mods/dist](goggles-mods/dist) und wurde aus den Quellen gebaut.

## Credits und Lizenz

Basiert auf [Shramko Goggles Link](https://github.com/AndriiShramko/shramko-goggles-link) von Andrii Shramko. Veröffentlicht unter [GNU AGPL v3 oder neuer](LICENSE). Die Hinweise zu Urhebern, Drittprojekten und Zitierung stehen in [NOTICE](NOTICE), [THIRD_PARTY.md](THIRD_PARTY.md) und [UPSTREAM-CITATION.cff](UPSTREAM-CITATION.cff).

Experimentelle Software. Nutzung auf eigene Gefahr und ohne Gewährleistung. Siehe Abschnitte 15 und 16 der Lizenz. Dieses Projekt ist unabhängig von DJI.
