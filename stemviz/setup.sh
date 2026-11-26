#!/usr/bin/env bash
# Installation StemViz (Linux / macOS / WSL). Prérequis : Python 3.10+, Node 18+, ffmpeg.
set -euo pipefail
cd "$(dirname "$0")"
python3 -m venv .venv
. .venv/bin/activate
pip install --upgrade pip
if command -v nvidia-smi >/dev/null; then
  pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu128
fi
pip install -r requirements.txt
(cd remotion && npm install)
echo "OK — dépose une musique dans input/ puis : ./generer.sh"
