# LZ Passbild

Eine lokale Qt-Desktop-App für deutsche Passbildausschnitte. Sie verwendet OpenCV und das mitgelieferte YuNet-Modell. Fotos werden auf dem Rechner verarbeitet.

## Foto bearbeiten

1. Originaldatei öffnen oder ins Fenster ziehen. JPG, PNG, TIFF, WebP und HEIC werden unterstützt. Die App berücksichtigt die EXIF-Drehrichtung.
2. Profil wählen. Bei genau einem erkannten Gesicht setzt die App den ersten 35 × 45-mm-Ausschnitt anhand von Augen, Nase, Mund und geschätzter Kopfgröße. Der Erwachsenen-Zuschnitt zielt auf 75 % Kopfhöhe. Bei Kindern unter zehn Jahren liegt der Zielwert bei 65 %.
3. Ausschnitt ziehen und mit Mausrad oder Regler zoomen. Mit den Pfeiltasten lässt sich der fokussierte Ausschnitt pixelweise verschieben. Umschalt vergrößert den Schritt. Die Hilfslinien markieren die geschätzte Position von Scheitel, Augen und Kinn.
4. JPG oder PDF-Druckbogen speichern. Das JPG ist 840 × 1080 Pixel groß und enthält ein sRGB-Profil. Der 150 × 100-mm-Bogen enthält acht 35 × 45-mm-Fotos. Für die tatsächlichen Maße beim Drucken 100 % wählen.

Die Bildprüfung zeigt Hinweise zu Auflösung, Kopfausschnitt, Kopfhaltung, Schärfe, Ausleuchtung und den seitlichen sowie oberen Hintergrundbereichen. Kopfgröße und -haltung sind Schätzungen. Bei Babys, Kopfbedeckungen und knapp aufgenommenen Bildern besonders sorgfältig prüfen. Mimik, Blick, verdeckte Augen, Scheitel, Schatten und Hintergrund lassen sich in der Vorschau visuell beurteilen. Bei keinem oder mehreren erkannten Gesichtern setzt die App einen mittigen Startausschnitt und zeigt einen Hinweis.

## Amtliche Ausweisanträge und Echtheit

Anlage 8 der Passverordnung beschreibt unter anderem die Kopfgröße, Frontalansicht, Schärfe, Ausleuchtung und den Hintergrund. Für Reisepass und Personalausweis in Deutschland wird das digitale Foto in der Behörde aufgenommen oder über einen angebundenen Fotodienst bereitgestellt. § 16 PassV regelt auch, wann bei der Passbeantragung im Ausland ein Papierfoto möglich ist. [Anlage 8 PassV](https://www.gesetze-im-internet.de/passv_2007/anlage_8.html) · [§ 16 PassV](https://www.gesetze-im-internet.de/passv_2007/__16.html) · [BSI TR-03170](https://www.bsi.bund.de/DE/Themen/Unternehmen-und-Organisationen/Standards-und-Zertifizierung/Technische-Richtlinien/TR-nach-Thema-sortiert/tr03170/tr-03170.html)

Die App speichert eigene JPG- und PDF-Dateien für Vorschau, Druck oder Anwendungen, die Dateien akzeptieren. Sie kann weder die Aufnahmeherkunft beglaubigen noch Morphing oder KI-Manipulation aus einer einzelnen Datei zuverlässig bestimmen. Der Export verwendet Ausschnitt und Skalierung des Fotos, mit optionaler Drehung und Farbprofilkonvertierung. Die Originaldatei bleibt erhalten. Es gibt keine Gesichtsretusche oder Hintergrundersetzung.

## Start und Build

Die Python-App verwendet Qt Widgets ohne Browser oder Electron. Die Pakete enthalten die Laufzeit. Den gesamten entpackten Ordner auf Windows und Linux zusammenlassen. Unter Linux werden für die Oberfläche die Qt-Systembibliotheken der Distribution benötigt, unter Debian oder Ubuntu beispielsweise `libegl1 libgl1 libxkbcommon-x11-0 libxcb-cursor0 libdbus-1-3 libfontconfig1` sowie GLib (`libglib2.0-0t64` unter Ubuntu 24.04). Das macOS-Paket benötigt macOS 15 oder neuer.

Mit Python 3.12 aus dem Quellcode starten:

```sh
python -m pip install -r requirements.txt
python passbild.py
```

Zum Paketieren gPhoto2 mit Kameramodulen auf dem Build-Rechner bereitstellen (Homebrew, apt oder MSYS2 UCRT64). Unter Windows GPHOTO2_BIN auf die gphoto2.exe setzen. Der letzte Schritt kopiert CLI, Treiber und Bibliotheken ins Paket.

```sh
python -m pip install -r requirements-build.txt
python -m PyInstaller --noconfirm Passbild.spec
python bundle_camera.py
```

Die Build-Matrix umfasst macOS auf Apple Silicon und Intel, Windows x64 sowie Linux x64 und ARM64. Der Pakettest `--self-test` prüft das Laden des Modells und beide Exportpfade. [Build-Workflow](.github/workflows/build.yml)

YuNet stammt aus dem [OpenCV Model Zoo](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet). Das mitgelieferte Modell ist unter MIT lizenziert. [Modelllizenz](assets/YUNET-LICENSE)



## Studio ab 0.2

Unter **Studio** eine Systemkamera wählen oder zuvor ein Porträt öffnen. Nach Prüfung des Ausschnitts und der Einwilligung eine Frist wählen und den privaten Studiocode erstellen. Der A6-Beleg lässt sich als PDF sichern und über den Systemdialog des PDF-Readers drucken. Den Code vor dem Schließen sichern. Ohne ihn ist kein Nachdruck möglich.

Am selben Rechner genügt der Code per Kamera, PNG oder Handscanner. Für einen zweiten Arbeitsplatz das verschlüsselte .lzphoto-Paket getrennt vom Code übergeben und beim Abruf auswählen. Wer beides besitzt, kann das Bild entschlüsseln. Die App prüft die Abruffrist anhand der lokalen Uhr. Die Frist schützt keine externen Kopien vor einer Entschlüsselung außerhalb der App. Die lokale Datenbank entfernt abgelaufene Einträge beim nächsten Zugriff. Exportierte Kopien separat verwalten.

Der Studiocode ist ein eigenes Testformat. Er ist beim Bürgeramt ungültig. Die App hat keine Behördenanbindung oder Zertifizierung. Die Kamera kann auch virtuelle Quellen anzeigen. Die Bildprüfung bestätigt weder eine Liveaufnahme noch die Identität.

## Kamera ab 0.3

**Studio → USB-Kamera · gPhoto2** öffnet die Geräteauswahl. Andere Kamera-Apps sollten die Kamera vorher freigeben. Mit **Suchen** die USB-Ports neu erkennen. Erst **Einstellungen laden**, dann beispielsweise ISO, Blende, Belichtungszeit, Weißabgleich oder Fokus auswählen. Sichtbarkeit und Schreibzugriff hängen von Kamera, Aufnahmeprogramm und Treiber ab. Auswahlwerte, Schalter und Zahlenbereiche können geändert werden. Text, Datumsfelder und Statusangaben dienen zur Anzeige. Autofokus erscheint als eigener bedienbarer Knopf, wenn die Kamera eine passende Aktion meldet.

**Live-Vorschau** holt einzelne Vorschaubilder. Bei langsamer USB-Verbindung kann die Aktualisierung mehrere Sekunden dauern. **Aufnehmen** löst die Kamera aus und lädt das Bild. Alternativ startet **Am Gehäuse auslösen** ein Zeitfenster von zehn Sekunden. Einmal auslösen. Bei mehreren übertragenen Bildern übernimmt die App ein unterstütztes Bild. Für RAW-Aufnahmen an der Kamera RAW + JPEG einstellen. Die App fordert mit --keep den Erhalt der Kameradateien an. Die Speicherung hängt vom Aufnahmeziel der Kamera ab. Temporäre Downloads werden beim Schließen entfernt.

Die Release-Pakete enthalten gPhoto2 samt Kamera- und Portmodulen. Beim Start aus dem Quellcode wird die CLI im PATH oder über GPHOTO2_BIN gesucht. Unter Windows hängt der USB-Zugriff vom vorhandenen Gerätetreiber ab. Die Webcam arbeitet unabhängig davon.

Webcam und gPhoto2 zeigen während der Vorschau Hinweise zur Gesichtszahl, Kopfposition, Hintergrundstruktur und Beleuchtung. Die Prüfung nach der Aufnahme verwendet die größere Bilddatei. Die Randprüfung kann Haare und Kleidung als Hindernis einstufen. Helligkeit und Seitenunterschiede werden an geschätzten Stirn- und Wangenbereichen gemessen. Die Schwellen sind heuristisch. Die endgültige Beurteilung bleibt beim Fotografen.
