#!/usr/bin/env bash
# P0-E: bootstrap the APRIL Lean environment (Lean v4.22.0-rc4 + Mathlib).
#
# This is the expensive, honest part of Phase 0: it builds the environment the
# official verifier (uw-math-ai/lean-error-correction) pins in pyproject.toml
# (`lean_version = "v4.22.0-rc4"`), so that correct/incorrect/replayed proofs
# can be checked by the real Lean 4 kernel instead of by string comparison.
#
# Everything is logged; the script never aborts the caller, and on failure it
# leaves an explicit marker file so the report can state the limitation.
set -uo pipefail

ENVDIR="${1:-$HOME/april-lean-env}"
LEAN_TOOLCHAIN="leanprover/lean4:v4.22.0-rc4"
export PATH="$HOME/.elan/bin:$PATH"
LOG="$ENVDIR/bootstrap.log"
MARK_OK="$ENVDIR/ENV_OK"
MARK_FAIL="$ENVDIR/ENV_FAILED"

mkdir -p "$ENVDIR"
: > "$LOG"
exec > >(tee -a "$LOG") 2>&1

echo "=== APRIL Lean env bootstrap $(date -Is) ==="
echo "target: $LEAN_TOOLCHAIN   dir: $ENVDIR"
lean --version || true

rm -f "$MARK_OK" "$MARK_FAIL"

if [ ! -f "$ENVDIR/lean-toolchain" ]; then
  echo "$LEAN_TOOLCHAIN" > "$ENVDIR/lean-toolchain"
fi
cd "$ENVDIR" || exit 1

# --- 1. toolchain -----------------------------------------------------------
echo "--- step 1/4: elan toolchain install ---"
if ! elan toolchain install "$LEAN_TOOLCHAIN"; then
  echo "FATAL: toolchain install failed"; touch "$MARK_FAIL"; exit 1
fi
elan toolchain list

# --- 2. project definition --------------------------------------------------
cat > lakefile.toml <<'EOF'
name = "april_verify"
defaultTargets = ["AprilVerify"]

[[require]]
name = "mathlib"
scope = "leanprover-community"
version = "v4.22.0-rc4"

[[lean_lib]]
name = "AprilVerify"
EOF
mkdir -p AprilVerify
cat > AprilVerify.lean <<'EOF'
import Mathlib
EOF

# --- 3. resolve dependency graph -------------------------------------------
echo "--- step 2/4: lake update (clone mathlib) ---"
if ! timeout 3600 lake update; then
  echo "FATAL: lake update failed (network or revision mismatch)"; touch "$MARK_FAIL"; exit 1
fi
echo "mathlib rev: $(python3 - <<'PY'
import json
try:
    m=json.load(open("lake-manifest.json"))
    for p in m.get("packages",[]):
        if p.get("name")=="mathlib": print(p.get("rev"))
except Exception as e: print("?",e)
PY
)"

# --- 4. precompiled olean cache --------------------------------------------
echo "--- step 3/4: lake exe cache get ---"
if ! timeout 7200 lake exe cache get; then
  echo "WARN: cache get failed; falling back to building Mathlib from source"
fi

echo "--- step 4/4: build (import Mathlib) ---"
if timeout 21600 lake build; then
  echo "ENV_OK: Lean+Mathlib usable"
  touch "$MARK_OK"
else
  echo "FATAL: lake build failed"
  touch "$MARK_FAIL"
  exit 1
fi

echo "--- smoke: version + a one-line Mathlib proof ---"
cat > /tmp/april_smoke.lean <<'EOF'
import Mathlib
theorem april_smoke (a b : ℝ) (h : a = b) : a = b := by exact h
EOF
timeout 600 lean /tmp/april_smoke.lean && echo "SMOKE_OK"
echo "=== done $(date -Is) ==="
