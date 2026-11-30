# Goggles 3 macOS Sender

Mac-Bildschirm → **DJI Goggles 3** über USB. Eine Startdatei erledigt alles:

1. Brille per USB erkennen (Modell/Firmware) und temporären Service-Modus einschalten,
2. den **Eyepiece-Empfänger aus den mitgelieferten Binärdateien auf die Brille installieren** (natartos PR #5, aus Quellen gebaut),
3. die ADB-Portweiterleitung 42420 einrichten,
4. den Bildschirm mit AVFoundation/H.264 bei 1920 × 1080 streamen und Headtracking an opentrack weitergeben.

`READY` erscheint erst, wenn die Brille wirklich Bilder anzeigt. Getestet auf Apple Silicon mit Goggles 3, Firmware `01.00.0800`, macOS 26.3.

## Starten

**Variante A – nur eine Datei:** `Goggles-3-Stream-Einzeln.command` herunterladen, ausführbar machen und doppelklicken. Beim ersten Start entpackt sie Code + Empfänger nach `~/Library/Application Support/Goggles3MacSender/app`. Die Einstellungen liegen daneben in `Goggles-3-Einstellungen.txt` und bleiben beim Aktualisieren erhalten.

**Variante B – aus dem Repository:** `git clone` und `Goggles-3-Stream.command` im Repository-Ordner doppelklicken. Hier liegen Einstellungen und Code direkt im Ordner.

Zum Beenden: **Ctrl+C** im Terminalfenster.

```
./Goggles-3-Stream.command --selfcheck   # Werkzeuge, USB und Empfängerdateien prüfen
./Goggles-3-Stream.command --version
```

## Voraussetzungen auf dem Mac

Die App bringt den Empfänger für die Brille mit; auf dem Mac müssen einmal installiert sein:

- Python 3
- FFmpeg mit `avfoundation`, `libx264`, `drawtext` und `h264_metadata`
- `adb` (platform-tools)
- libusb 1.0 + PyUSB (`python3 -m pip install pyusb`)
- Bildschirmaufnahme-Berechtigung: **Systemeinstellungen → Datenschutz & Sicherheit → Bildschirmaufnahme** für das Terminal aktivieren und danach neu starten.

Ohne Homebrew funktioniert die Installation in `~/.local`; Details in [docs/MACOS.md](docs/MACOS.md). Der Starter nennt genau, was fehlt. Es wird kein USB-Treiber ausgetauscht.

## Einstellungen

`Goggles-3-Einstellungen.txt`:

| Wert | Bedeutung |
|---|---|
| `FPS` | 30, 50, 60, 70, 75, 90, 100 oder 120 (Standard 60) |
| `MBIT` | Bitrate 1–100 (Standard 20; 40 für mehr Details) |
| `SHOW_FPS` | 1 = gemessene Empfänger-FPS unten links einblenden, 0 = aus |

Nach Ändern die Startdatei neu starten.

## Problemlösung

- **Brille nicht in `adb devices -l` sichtbar:** Datenkabel prüfen. Der Starter schaltet den Service-Modus selbst über USB ein; nach einem Neustart der Brille muss er erneut gestartet werden.
- **Port 42420 nicht erreichbar:** Der Starter richtet die Weiterleitung automatisch ein. Falls manuell nötig (nur bei einem ADB-Gerät): `adb -d forward --no-rebind tcp:42420 tcp:42420` und mit `adb forward --list` prüfen. Bei mehreren Geräten `-d` durch `-s SERIAL` ersetzen.
- **Empfänger nach Neustart der Brille weg:** Normal, er wird beim nächsten Start wieder installiert. Root/Service-Modus sind nur temporär.
- **Schwarzes oder eingefrorenes Bild:** Bildschirmaufnahme-Berechtigung für das Terminal prüfen und das Terminal neu starten. Mit `SHOW_FPS=1` sieht man, ob die Empfänger-FPS weiterlaufen.

## Selbsttest ohne Brille

```bash
python3 eyepiece-pc/selftest.py --source test --frames 120 --fps 60
python3 -m unittest discover -s tests
```

Der Selbsttest benutzt einen lokalen Empfänger und braucht keine Goggles.

## Sicherheit und Lizenzen

Service-Modus/Root sind temporär und verschwinden beim Ausschalten der Brille. Es wird nie `/system` beschrieben; die Empfängerdateien liegen unter `/vendor/natartos/` und `/data`. Die mitgelieferten aarch64-Binärdateien stammen aus einer unveränderten Builds natartos PR #5 @ `f51ba1d` (See-on-Risk: nur auf eigenem Gerät verwenden).

Basiert auf [Shramko Goggles Link](https://github.com/AndriiShramko/shramko-goggles-link) von Andrii Shramko, AGPL-3.0-or-later. Urheber, pinned Commits und Lizenzen stehen in [NOTICE](NOTICE), [THIRD_PARTY.md](THIRD_PARTY.md) und [UPSTREAM-CITATION.cff](UPSTREAM-CITATION.cff). FFmpeg läuft als eigenes Programm. Nicht mit DJI verbunden; Nutzung auf eigenes Risiko.
