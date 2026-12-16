#!/usr/bin/env bash
# One-time setup on a fresh Colab runtime (about 8-15 minutes). Safe to run again.
cd "$(dirname "$0")/.." || exit 1
echo "== GPU =="
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader || echo "!! NO GPU: Runtime > Change runtime type > T4 GPU, then Run all again"
export DEBIAN_FRONTEND=noninteractive
echo "== system libraries (browser + GPU graphics) =="
apt-get update -qq >/dev/null 2>&1
for pkg in libnss3 libdbus-1-3 libatk1.0-0 libatk-bridge2.0-0 libgbm1 libasound2 libasound2t64 libxrandr2 libxkbcommon0 libxfixes3 \
  libxcomposite1 libxdamage1 libpango-1.0-0 libcairo2 libcups2 libegl1 libgl1 libvulkan1 mesa-vulkan-drivers libglu1-mesa xz-utils curl; do
  apt-get install -y -qq "$pkg" >/dev/null 2>&1 || echo "  (skipped $pkg - not available here, usually fine)"
done
DRV=$(nvidia-smi --query-gpu=driver_version --format=csv,noheader 2>/dev/null | head -1 | cut -d. -f1)
if [ -n "$DRV" ]; then
  apt-get install -y -qq "libnvidia-gl-$DRV" >/dev/null 2>&1 && echo "NVIDIA graphics libs $DRV installed" || echo "(no matching NVIDIA graphics package; will test what works)"
fi
pip -q install flask >/dev/null 2>&1
echo "== uv (Python manager) =="
mkdir -p runtime/uv
if [ ! -x runtime/uv/uv ]; then
  pip -q install uv >/dev/null 2>&1
  UVBIN="$(command -v uv || true)"
  [ -n "$UVBIN" ] || { curl -LsSf https://astral.sh/uv/install.sh | sh >/dev/null 2>&1; UVBIN="$(command -v uv || ls /root/.local/bin/uv /usr/local/bin/uv 2>/dev/null | head -1)"; }
  [ -n "$UVBIN" ] && cp "$UVBIN" runtime/uv/uv && chmod +x runtime/uv/uv
fi
[ -x runtime/uv/uv ] && runtime/uv/uv --version || { echo "!! could not set up uv"; exit 1; }
echo "== Shorts Processor install (Python, Node, ffmpeg, Remotion, browser, speech model) =="
bash start.sh --setup-only || { echo "!! install failed - scroll up for the error, then press Run again"; exit 1; }
echo "== testing graphics modes =="
python3 colab/gl_probe.py
echo "== SETUP FINISHED =="
