#!/usr/bin/env bash
# -----------------------------------------------------------------------------
#  HR CV Screener - one-command start (Linux / macOS)
#  Creates a virtual environment, installs requirements, initialises the
#  database and starts the app at http://127.0.0.1:5000
#  Optional: VENV_DIR=/path/to/venv ./run.sh
# -----------------------------------------------------------------------------
set -euo pipefail
cd "$(dirname "$0")"

VENV_DIR="${VENV_DIR:-$(pwd)/venv}"
VPY="$VENV_DIR/bin/python"

if [ ! -x "$VPY" ]; then
  PY=""
  for cand in python3.11 python3.12 python3.13 python3; do
    if command -v "$cand" >/dev/null 2>&1 && \
       "$cand" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
      PY="$cand"; break
    fi
  done
  if [ -z "$PY" ]; then
    echo "[ERROR] Python 3.11 or newer is required (e.g. sudo apt install python3.11 python3.11-venv)." >&2
    exit 1
  fi
  echo "Creating virtual environment with $PY ..."
  "$PY" -m venv "$VENV_DIR"
fi

# install requirements only when requirements.txt changed
if ! cmp -s requirements.txt "$VENV_DIR/requirements.installed"; then
  echo "Installing requirements (first run can take several minutes)..."
  "$VPY" -m pip install --upgrade pip >/dev/null
  "$VPY" -m pip install --default-timeout 120 -r requirements.txt
  cp requirements.txt "$VENV_DIR/requirements.installed"
fi

"$VPY" manage.py init
"$VPY" manage.py fetch-tessdata || echo "[WARN] Tesseract language data could not be prepared - see README 'OCR setup'."
"$VPY" manage.py download-models || echo "[WARN] Embedding model not downloaded - the Local model provider stays unavailable until it is."

echo
echo "Starting HR CV Screener (default address http://127.0.0.1:5000, set PORT/HOST in .env to change it)"
exec "$VPY" run.py
