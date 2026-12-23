# video-to-3d-pipeline (`v3d` & **v3d Studio**)

Eine konfigurierbare **Video- & Bilder → 3D-Photogrammetrie-Pipeline** inklusive leichter, plattformübergreifender Desktop-App (**`v3d Studio`**) für **Windows und Linux**.

## Highlights

- **Desktop-App `v3d Studio` (Windows & Linux):**
  - Eingabe frei wählbar: **Video-Datei** (`.mp4`, `.mov`, `.mkv`, `.avi`, `.webm`) **oder** **Bilder-Ordner** (`.jpg`, `.png`, `.tif`, `.webp`, inkl. automatischer EXIF-Drehung & optionalem Unschärfefilter).
  - **Motiv-Modus `Objekt` vs. `Szene`:**
    - **Einzelobjekt:** `exhaustive` Matching für 360°-Umrundungen + optionales **CAD-Zielmaß in mm** (`--target-size-mm`).
    - **Ganze Szene / Raum:** `sequential` Matching (mit höherem Overlap, deutlich schneller & RAM-schonender).
  - **Qualitäts-Profile** mit automatischer RAM-/Hardware-Warnung (`fast-preview`, `object-color`, `scene-blender`, `scene-4k-max`, `object-cad`) + aufklappbare Experten-Parameter.
  - **Frei wählbare Export-Formate:**
    - **Blender / Vollfarbe:** `glb` *(Texturen direkt eingebettet – nie wieder rosa!)*, `blend` *(komprimiert, gepackte Texturen, öffnet direkt im **Material Preview**)*, `obj` (+ `.mtl`), `ply` *(dichte farbige Punktwolke)*.
    - **CAD / Einzelobjekt:** `stl` *(bereinigt, in mm skaliert)*, optional `step` *(via `cadquery`/OpenCASCADE)*.
  - **Komfort:** System-Check-Leiste (`ffmpeg`, `colmap`, `OpenMVS`, `blender`, CPU/RAM/GPU), Trockenlauf („Plan prüfen“), Live-Log-Konsole, Abbrechen-Button, „Ausgabeordner öffnen“ und automatisches Speichern der letzten Einstellungen (`~/.v3d_studio.json`).

## Desktop-App starten oder als Executable bauen

### Direkt über Python (Windows & Linux)

```bash
pip install -e ".[vision]"
v3d-gui
```

### Als eigenständige `.exe` (Windows) bauen

```bat
scripts\build_windows.bat
```

Erzeugt `dist\v3d-studio.exe`. *(Hinweis: Die externen Rechen-Tools `ffmpeg`, `colmap`, `OpenMVS` und optional `blender` müssen auf dem Zielrechner im `PATH` liegen – `v3d Studio` zeigt dir oben direkt an, welche gefunden wurden.)*

### Als eigenständige Binary (Linux) bauen

```bash
chmod +x scripts/build_linux.sh
./scripts/build_linux.sh
```

Erzeugt `dist/v3d-studio`.

### Automatische Builds über GitHub Actions

Der Workflow `.github/workflows/build-desktop.yml` baut bei jedem Push auf `main` oder Tag `v*` automatisch beide Artefakte:
- **`v3d-studio-windows`** (`v3d-studio.exe`)
- **`v3d-studio-linux`** (`v3d-studio`)

## Installation der System-Tools (Ubuntu)

```bash
chmod +x scripts/install_ubuntu.sh
./scripts/install_ubuntu.sh
```

## CLI-Beispiele

```bash
# Systemprüfung
v3d check

# Einzelobjekt aus Video (Blender + CAD STL in mm)
v3d run -i input/part.mp4 -o output/part --mode object --profile object-cad --formats glb,blend,stl --target-size-mm 120 --axis max

# Komplexe 4K-Szene aus Video
v3d run -i input/scene_4k.mp4 -o output/scene --mode scene --profile scene-4k-max --formats glb,blend,ply

# Einzelobjekt aus einem Foto-Ordner (unscharfe 15 % verwerfen)
v3d run -i input/photos/ -o output/photos_obj --mode object --drop-blurry 0.15 --formats glb,blend,stl
```

## Empfohlene Aufnahme

- **Für schnelle/zuverlässige Ergebnisse:** `1080p`, `30 fps`, **SDR (kein HDR!)**, AE/AF gesperrt, 60–80 % Überlappung.
- **Für komplexe 4K-Szenen:** 4K **SDR**, langsame & gleichmäßige Bewegung, weiches Licht. Auf Hosts mit < 16 GiB RAM `openmvs_level=1` oder zusätzlichen Swap einplanen.

## Hinweis zu `.step`-Dateien

Photogrammetrie liefert ein Dreiecksnetz (*Mesh*), keine parametrischen CAD-Flächen (B-Rep). Die optionale `step`-Ausgabe konvertiert das skalierte STL über OpenCASCADE in ein facettiertes STEP-Modell. Für technische Bauteile mit exakten Ebenen, Bohrungen und Radien empfiehlt sich Reverse Engineering auf Basis der maßhaltigen `.stl`-Datei.

## Datenschutz & Lizenz

- Dieses Repository enthält keine Zugangsdaten, Tokens, Hostnamen oder IP-Adressen.
- Eingabemedien, 3D-Exporte, Arbeitsverzeichnisse und `.env`-Dateien sind über `.gitignore` ausgeschlossen.
- Lizenz: [MIT](LICENSE)
