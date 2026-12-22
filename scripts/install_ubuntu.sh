#!/usr/bin/env bash
set -euo pipefail

# Repeatable installer for Ubuntu 22.04 / 24.04 / 26.04 hosts.
# Installs core photogrammetry system packages and sets up a Python virtual environment.

echo "[1/3] Installing system packages..."
sudo apt-get update -qq
sudo apt-get install -y --no-install-recommends \
  ffmpeg \
  colmap \
  blender \
  meshlab \
  python3-venv \
  python3-dev \
  libgl1 \
  libglib2.0-0 \
  libsm6 \
  libxext6 \
  libxrender1
# Workaround for Ubuntu 26.04 packaging where colmap omits libposelib runtime dep
if apt-cache show libposelib >/dev/null 2>&1; then
  sudo apt-get install -y --no-install-recommends libposelib
fi

echo "[2/3] Creating Python virtual environment (.venv)..."
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_DIR}"

if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi

.venv/bin/pip install --upgrade pip wheel
.venv/bin/pip install -e ".[vision]"

echo "[3/3] Verifying installation..."
.venv/bin/v3d check

echo ""
echo "Done. Optional CAD STEP support: .venv/bin/pip install -e '.[cad]'"
echo "Note: For CPU-only full-color dense meshing, install OpenMVS binaries so InterfaceCOLMAP/DensifyPointCloud/ReconstructMesh/TextureMesh are on PATH."
