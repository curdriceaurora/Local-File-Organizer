#!/usr/bin/env bash
# Shared by local macOS checks and the hosted compatibility matrices.
set -euo pipefail

EXTRAS="dev,audio,video,dedup,scientific,search,archive,parsers,cad,build,llama"
if [ "$(uname)" = "Darwin" ]; then EXTRAS="$EXTRAS,mlx"; fi
bash scripts/pip_install_retry.sh -e ".[$EXTRAS]"

python scripts/probe_python_support.py

pytest tests/services/deduplication/test_dedup_embedder.py \
       tests/services/deduplication/test_dedup_semantic.py \
       tests/services/deduplication/test_image_dedup.py \
       tests/services/search/test_vector_index.py \
       tests/services/search/test_embedding_cache.py \
       tests/services/video/test_scene_detector.py \
       tests/unit/services/video/test_scene_detector.py \
       --override-ini="addopts=" -p no:randomly --timeout=120 -q

WORK="$RUNNER_TEMP/pyi-probe"
mkdir -p "$WORK"
printf 'import sys\nprint("bundle OK on", sys.version.split()[0])\n' > "$WORK/probe_hello.py"
pyinstaller --onefile --distpath "$WORK/dist" --workpath "$WORK/build" \
  --specpath "$WORK" "$WORK/probe_hello.py" --log-level ERROR
BIN="$WORK/dist/probe_hello"
[ -f "$BIN.exe" ] && BIN="$BIN.exe"
"$BIN"
