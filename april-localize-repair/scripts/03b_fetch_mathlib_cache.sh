#!/usr/bin/env bash
# Fetch Mathlib's precompiled olean cache and build the project.
# Waits for any in-flight `lake update` to release the package lock first.
set -uo pipefail
ENVDIR="${1:-$HOME/april-lean-env}"
export PATH="$HOME/.elan/bin:$PATH"
LOG="$ENVDIR/cache_build.log"
: > "$LOG"
exec > >(tee -a "$LOG") 2>&1

cd "$ENVDIR" || exit 1
echo "=== cache+build start $(date -Is) ==="

echo "--- waiting for competing lake/git processes to finish ---"
for i in $(seq 1 240); do
  if ! pgrep -f "lake update" >/dev/null 2>&1; then
    echo "no lake update running (after ${i} checks)"
    break
  fi
  sleep 15
done

echo "--- lake exe cache get ---"
if ! timeout 7200 lake exe cache get; then
  echo "WARN: cache get failed or timed out"
fi

echo "--- lake build AprilVerify ---"
if timeout 21600 lake build 2>&1 | tail -40; then
  echo "BUILD_OK"
else
  echo "WARN: lake build returned non-zero"
fi

echo "--- probe: one-line proof through `lake env lean` ---"
mkdir -p .april_verify_tmp
cat > .april_verify_tmp/probe.lean <<'EOF'
import Mathlib
theorem april_probe : (1 : ℕ) = 1 := rfl
EOF
if timeout 1800 lake env lean .april_verify_tmp/probe.lean; then
  echo "PROBE_OK"
  touch "$ENVDIR/ENV_OK"
else
  echo "PROBE_FAILED"
  touch "$ENVDIR/ENV_FAILED"
fi
echo "=== done $(date -Is) ==="
du -sh "$ENVDIR/.lake"
