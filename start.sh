#!/usr/bin/env bash
# Linux / macOS launcher (Windows users: use START_HERE.bat)
cd "$(dirname "$0")" || exit 1
ROOT="$PWD"; RT="$ROOT/runtime"; mkdir -p "$RT/tmp" "$RT/uv"
export TMPDIR="$RT/tmp" UV_CACHE_DIR="$RT/uv-cache" UV_PYTHON_INSTALL_DIR="$RT/python" UV_PYTHON_PREFERENCE=only-managed PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1
if [ ! -x "$RT/uv/uv" ]; then
  echo "First run: downloading uv ..."
  curl -LsSf https://astral.sh/uv/install.sh | env UV_UNMANAGED_INSTALL="$RT/uv" sh || { echo "could not download uv"; exit 1; }
fi
[ -x "$RT/venv/bin/python" ] || "$RT/uv/uv" venv "$RT/venv" --python 3.12 || exit 1
"$RT/venv/bin/python" "$ROOT/app/processor.py" "$@"
