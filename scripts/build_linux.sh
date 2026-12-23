#!/usr/bin/env bash
set -euo pipefail

# Build standalone Linux binary for v3d Studio (dist/v3d-studio)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_DIR}"

if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi

.venv/bin/pip install --upgrade pip wheel
.venv/bin/pip install -e ".[vision,build]"

.venv/bin/pyinstaller --noconfirm --onefile --windowed \
  --name v3d-studio \
  --paths src \
  scripts/launch_gui.py

echo ""
echo "Done! Binary created at: dist/v3d-studio"
