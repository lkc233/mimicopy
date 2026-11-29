#!/bin/bash
# GAME (openvpi, successor of SOME): singing voice -> note MIDI.
# Usage: tools/run_game.sh <vocal.wav> <out.mid> [language=ja] [extra infer.py options...]
#   GAME_SIZE=large|medium|small (default large; weights in models/weights/game/<size>/)
#   Picks the GPU with most free memory unless CUDA_VISIBLE_DEVICES is set.
# Also writes <out>.csv (onset, offset, float pitch) next to the MIDI.
set -e
R=$(cd "$(dirname "$0")/.." && pwd)
in=$(realpath "$1"); out=$(realpath -m "$2"); lang=${3:-ja}; shift; shift; [ $# -gt 0 ] && shift
size=${GAME_SIZE:-large}
model=$R/models/weights/game/$size/GAME-1.0-$size/model.pt
[ -z "$CUDA_VISIBLE_DEVICES" ] && export CUDA_VISIBLE_DEVICES=$(nvidia-smi --query-gpu=index,memory.free --format=csv,noheader,nounits | sort -t, -k2 -n -r | head -1 | cut -d, -f1)
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
cd "$R/models/GAME"
# GAME samples its segmentation (D3PM) and has no seed option: fix the seed so that a rerun gives the same notes
"$R/.venv-game/bin/python" -c "import sys, runpy, torch; torch.manual_seed(0); sys.argv[0] = 'infer.py'; runpy.run_path('infer.py', run_name='__main__')" \
  extract "$in" -m "$model" -l "$lang" --output-formats mid,csv --output-dir "$tmp" "$@"
stem=$(basename "${in%.*}")
mkdir -p "$(dirname "$out")"
mv "$tmp/$stem.mid" "$out"; mv "$tmp/$stem.csv" "${out%.mid}.csv"
echo "wrote $out"
