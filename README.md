# Goggles 3 macOS Sender

Mac-Bildschirm → **DJI Goggles 3** über USB. Eine Startdatei erledigt alles:

1. Brille per USB erkennen (Modell/Firmware) und temporären Service-Modus einschalten,
2. den **Eyepiece-Empfänger aus den mitgelieferten Binärdateien auf die Brille installieren** (natartos PR #5, aus Quellen gebaut),
3. die ADB-Portweiterleitung 42420 einrichten,
4. den Bildschirm mit AVFoundation/H.264 bei 1920 × 1080 streamen und Headtracking an opentrack weitergeben.

`READY` erscheint erst, wenn die Brille wirklich Bilder anzeigt. Getestet auf Apple Silicon mit Goggles 3, Firmware `01.00.0800`, macOS 26.3.

## Starten – die Komplettdatei

**Am einfachsten zum Versenden: `Goggles-3-Stream-Komplett.zip` (~28 MB).** Enthalten ist `Goggles-3-Stream-Komplett.command` mit korrekt gesetztem Ausführungsrecht. Nach dem Entpacken (Archive Utility ist eingebaut) einfach doppelklicken.

Die `.command` enthält bereits Python 3, PyUSB, libusb, ffmpeg, adb, den Sender und den Eyepiece-Empfänger für die Brille. Freunde müssen **nichts installieren**: Brille per Datenkabel anschließen, Datei starten. Beim ersten Start entpackt sie sich selbst nach `~/Library/Application Support/Goggles3Komplett/app`. Die Einstellungen liegen daneben und bleiben beim Aktualisieren erhalten.

- **Meldung „keine Zugriffsrechte" nach direktem Browser-Download der `.command`:** Browser entfernen oft das Ausführungsrecht. Dann einmal im Terminal `chmod +x ~/Downloads/Goggles-3-Stream-Komplett.command` eingeben — oder einfach das ZIP benutzen.
- macOS weist heruntergeladene Dateien zunächst als „quarantiniert" aus. Falls der Doppelklick blockiert wird: in Finder auf die Datei **Rechtsklick → Öffnen** (einmalig bestätigen). Alternativ im Terminal `xattr -d com.apple.quarantine ~/Downloads/Goggles-3-Stream-Komplett.command`.
- Die **Bildschirmaufnahme-Berechtigung** muss einmalig erteilt werden: **Systemeinstellungen → Datenschutz & Sicherheit → Bildschirmaufnahme** für das Terminal aktivieren und danach neu starten. Das ist keine Installation, sondern eine macOS-Sicherheitsabfrage.
- Die Komplettdatei ist für **Apple Silicon (M1/M2/M3/M4)** gebaut. Für Intel-Macs ist der Build derzeit nicht enthalten.
- Zum Beenden: **Ctrl+C** im Terminalfenster.

```
./Goggles-3-Stream-Komplett.command --selfcheck   # alles drin? USB, Empfänger, Werkzeuge
./Goggles-3-Stream-Komplett.command --version
```

## Weitere Varianten

- `Goggles-3-Stream-Einzeln.command` (~350 KB) enthält nur Code + Empfänger und setzt Python 3, ffmpeg, adb und libusb auf dem Mac voraus.
- Aus dem Repository: `git clone` und `Goggles-3-Stream.command` im Ordner doppelklicken. Hier liegen Einstellungen und Code direkt im Ordner.
- Die Komplettdatei wird gebaut mit `bash scripts/build_macos_bundle.sh` (PyInstaller + lokal in `work/macos-tools/` bereitgestellte Binärdateien). Details in [docs/MACOS.md](docs/MACOS.md). Es wird kein USB-Treiber ausgetauscht.

## Einzelnes Spielfenster streamen

`Goggles-3-Spielfenster.command` aus dem geklonten Repository starten und das
gewünschte Fenster in der macOS-Fensterauswahl auswählen. Der Starter nimmt nur
dieses Fenster auf und gibt die Bilder direkt von ScreenCaptureKit an Apples
H.264-Hardware-Encoder weiter. Der Videostream wird in Full HD übertragen.
Zum Beenden **Ctrl+C** im Terminal drücken.

Voraussetzungen sind macOS 14 oder neuer, Python 3, die Xcode Command Line Tools
mit `swiftc` und ein bereits laufender Eyepiece-Empfänger, der auf
`127.0.0.1:42420` erreichbar ist. Die Swift-Hilfsdatei liegt im gleichen Ordner
wie der Starter und wird beim Start kompiliert. Für diesen Aufnahmepfad
wird FFmpeg nicht benötigt.

```sh
./Goggles-3-Spielfenster.command
./Goggles-3-Spielfenster.command --fps 90 --mbit 20
```

Standard sind 60 fps und 20 Mbit/s. Verfügbare FPS-Ziele sind 60, 70 und 90,
die Bitrate kann mit `--mbit` zwischen 1 und 60 Mbit/s eingestellt werden.
Die tatsächliche Bildrate hängt von Spiel und Mac ab. `--diagnose` zeigt
zusätzliche Messwerte zu Aufnahme, Kodierung und Versand. Die Diagnose ist
standardmässig deaktiviert.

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
