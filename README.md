# video-to-3d-pipeline (`v3d`)

Eine konfigurierbare **Video → 3D-Photogrammetrie-Pipeline** für Linux (CPU- und GPU-kompatibel) mit **wählbaren Export-Formaten** für **Blender** (vollfarbige Szenen & Objekte) und **CAD** (maßhaltige Einzelobjekte als `.stl` / `.step`).

## Features

- **Automatische Frame-Extraktion & Schärfefilter:** Erkennt Auflösung, FPS und HDR via `ffprobe`, wählt mit `ffmpeg` + Laplacian-Schärfemessung automatisch die schärfsten überlappenden Keyframes aus.
- **Flexible Rekonstruktion:**
  - `COLMAP` für Structure from Motion (SfM), automatisch CPU- oder NVIDIA-CUDA-Modus.
  - Automatische Nutzung von **OpenMVS** (falls installiert) für hochauflösende, texturierte Vollfarb-Meshes – auch rein auf der CPU.
  - Fallback auf `COLMAP` CUDA-MVS (mit GPU) bzw. farbige Punktwolke (CPU-only ohne OpenMVS).
- **Wählbare Export-Formate (`--formats`):**
  - **Blender / Vollfarbe:** `glb`, `obj` (+ `.mtl`/Texturen), `ply`, `blend` (inkl. gepackter Texturen, Studio-Weltlicht & Kamera über Headless-Blender).
  - **CAD / Maßhaltig:** `stl` (wasserdicht repariert, in Millimetern skaliert), optional `step` (via `cadquery`/OpenCASCADE).
- **Preset-Profile (`--profile`):** `fast-preview`, `object-color`, `scene-blender`, `object-cad` (über `config/profiles.example.yaml` anpassbar).

## Empfohlenes Videoformat

Für den ersten Test (insbesondere auf CPU-Systemen):

- **Auflösung:** **1080p (Full HD)**
- **Framerate:** **30 fps**
- **Dynamikumfang:** **SDR / 8-bit (kein HDR!)** – HDR (HLG/PQ) verfälscht ohne aufwendiges Tone-Mapping Farben und Texturen.
- **Aufnahmetipps:** Langsam und gleichmäßig um das Objekt gehen (60–80 % Überlappung), Belichtung/Fokus sperren, kein digitaler Zoom, weiches/diffuses Licht.
- **Für maßhaltige CAD-Dateien:** Eine bekannte Referenzlänge messen (oder einen Referenzmaßstab mitfilmen) und beim Lauf per `--target-size-mm` angeben.

## Installation (Ubuntu)

```bash
chmod +x scripts/install_ubuntu.sh
./scripts/install_ubuntu.sh
```

Optionale Erweiterungen:

```bash
# STEP-Export via OpenCASCADE / CadQuery
.venv/bin/pip install -e ".[cad]"
```

## Verwendung

### 1. Systemprüfung

```bash
.venv/bin/v3d check
```

### 2. Trockenlauf (Video prüfen, Plan anzeigen)

```bash
.venv/bin/v3d run -i input/video.mp4 -o output/test --profile object-color --dry-run
```

### 3. Vollfarbige Szene für Blender

```bash
.venv/bin/v3d run -i input/scene.mp4 -o output/scene --profile scene-blender --formats glb,obj,ply,blend
```

### 4. Einzelobjekt für CAD (maßhaltig in mm)

```bash
.venv/bin/v3d run -i input/part.mp4 -o output/part \
  --profile object-cad \
  --formats stl,step,obj \
  --target-size-mm 120 \
  --axis max
```

### 5. Vorhandenes Mesh nachträglich skalieren oder konvertieren

```bash
.venv/bin/v3d scale -i output/part/exports/scene.obj -o output/part/exports/part_mm.obj --target-size-mm 120 --axis max
.venv/bin/v3d export -i output/part/exports/part_mm.obj -o output/part/exports --formats glb,blend,stl,step
```

## Hinweis zu `.step`-Dateien

Photogrammetrie erzeugt ein Dreiecksnetz (*Mesh*), keine parametrischen CAD-Flächen (B-Rep). Die optionale `step`-Ausgabe konvertiert das skalierte, reparierte STL über OpenCASCADE in ein facettiertes STEP-Modell. Für klassische technische Bauteile mit exakten Ebenen, Bohrungen und Radien empfiehlt sich weiterhin das Reverse Engineering auf Basis der maßhaltigen `.stl`-Datei in FreeCAD oder einem anderen CAD-System.

## Sicherheit & Datenschutz

- Dieses Repository enthält keine Zugangsdaten, Tokens, Hostnamen oder IP-Adressen.
- Eingabevideos, 3D-Exporte, Arbeitsverzeichnisse und `.env`-Dateien sind über `.gitignore` ausgeschlossen.

## Lizenz

[MIT](LICENSE)
