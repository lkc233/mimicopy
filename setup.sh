#!/bin/bash
# MimiCopy 安装脚本。Linux x86_64 + NVIDIA GPU（CUDA 12.4 驱动）。
#
#   ./setup.sh                 全部装好（约 40 GB）
#   ./setup.sh envs models     只做其中几步：envs models weights tools soundlib fonts
#
# 需要：uv、git、curl、unzip；编译 sfizz_render 需要 cmake 和 g++；ffmpeg、fluidsynth 从系统装
# （apt 的 ffmpeg 也带上 torchcodec 要的 FFmpeg 动态库）：
#   sudo apt install ffmpeg fluidsynth cmake g++ unzip
# 每一步做过就跳过，失败了重跑即可。
set -e
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"
STEPS="${*:-envs models weights tools soundlib fonts}"
want() { [[ " $STEPS " == *" $1 "* ]]; }
say() { printf '\n\033[1;33m== %s\033[0m\n' "$*"; }
TORCH_INDEX=https://download.pytorch.org/whl/cu124

# ---------------------------------------------------------------- 1. Python 环境
# 每个模型一个环境，精确版本在 env/<名字>.txt
declare -A PY=([sep]=3.11 [mus]=3.12 [mir]=3.11 [sf]=3.10 [some]=3.10 [game]=3.10 [align]=3.10 [tag]=3.11)
if want envs; then
  for v in sep mus mir sf some game align tag; do
    if [ -x ".venv-$v/bin/python" ]; then echo ".venv-$v exists"; continue; fi
    say "creating .venv-$v (python ${PY[$v]})"
    uv venv -q --python "${PY[$v]}" ".venv-$v"
    uv pip install -q -p ".venv-$v/bin/python" -r "env/$v.txt" \
      --extra-index-url "$TORCH_INDEX" --index-strategy unsafe-best-match
  done
fi

# ---------------------------------------------------------------- 2. 模型代码（固定到测试过的版本）
clone() {  # clone <dir> <url> <commit> [--recursive]
  [ -d "models/$1/.git" ] && return
  say "cloning $1"
  git clone -q $4 "$2" "models/$1"
  git -C "models/$1" checkout -q "$3"
  [ "$4" = --recursive ] && git -C "models/$1" submodule update -q --init --recursive || true
}
if want models; then
  mkdir -p models
  clone GAME       https://github.com/openvpi/GAME                          69ba01ded0ddda5495e51ba373685f1be1a67ea2
  clone SOME       https://github.com/openvpi/SOME.git                      e523eef70777c1370199363de03eb37d66dce76e
  clone BACHI      https://github.com/AndyWeasley2004/BACHI_Chord_Recognition.git f0bead1a9ffad4720190a5e4ddc57c35926327aa
  clone lv-chordia https://github.com/openmirlab/lv-chordia.git             d8ab9ac99bce081bb79065d717f96e2c3b2099c8
  clone SongFormer https://github.com/ASLP-lab/SongFormer.git               139b2aa3b14bd1c6d961d0994e9fc975f1ef7fd5 --recursive
  clone Qwen3-ASR  https://github.com/QwenLM/Qwen3-ASR                      7c6daf77a2421100f5fb066495372c00129d39ff
  uv pip install -q -p .venv-mir/bin/python --no-deps -e models/lv-chordia
  uv pip install -q -p .venv-align/bin/python --no-deps -e models/Qwen3-ASR
  # SongFormer：允许用环境变量 SONGFORMER_DEVICE=cpu 在 CPU 上跑（tools/songformer_run.py）
  f=models/SongFormer/src/SongFormer/infer/infer.py
  grep -q SONGFORMER_DEVICE "$f" || sed -i 's/    device = f"cuda:{rank}"/    device = os.environ.get("SONGFORMER_DEVICE", f"cuda:{rank}")/' "$f"
fi

# ---------------------------------------------------------------- 3. 权重
# 分轨模型由 audio-separator、MuScriptor/Whisper/对齐模型/PE-A 由 Hugging Face 在第一次运行时自动下载
if want weights; then
  mkdir -p models/weights
  if [ ! -f models/weights/game/large/GAME-1.0-large/model.pt ]; then
    say "GAME weights"
    mkdir -p models/weights/game
    curl -L --fail -o models/weights/game/GAME-1.0-large.zip https://github.com/openvpi/GAME/releases/download/v1.0.0/GAME-1.0-large.zip
    unzip -q -o models/weights/game/GAME-1.0-large.zip -d models/weights/game/large
  fi
  if [ ! -f models/SOME/pretrained/rmvpe/model.pt ]; then
    say "RMVPE weights"
    mkdir -p models/SOME/pretrained/rmvpe
    curl -L --fail -o models/weights/rmvpe.zip https://github.com/yxlllc/RMVPE/releases/download/230917/rmvpe.zip
    unzip -q -o models/weights/rmvpe.zip -d models/SOME/pretrained/rmvpe
  fi
  if [ ! -d models/weights/bachi/pop909_film_kdec ]; then
    say "BACHI weights"
    .venv-sf/bin/python -c "from huggingface_hub import snapshot_download as s; s('Itsuki-music/BACHI_Chord_Recognition', repo_type='dataset', local_dir='models/weights/bachi', allow_patterns=['pop909_film_kdec/*'])"
  fi
  if [ ! -f models/SongFormer/src/SongFormer/ckpts/SongFormer.safetensors ]; then
    say "SongFormer weights"
    (cd models/SongFormer/src/SongFormer && "$ROOT/.venv-sf/bin/python" utils/fetch_pretrained.py)
  fi
  # 配器清单的 PANNs 权重（Zenodo 3987831，CC BY 4.0）和 AudioSet 类别表；tools/inv_tags.py 从 models/panns 读
  P=models/weights/panns; mkdir -p $P
  if [ ! -f "$P/Cnn14_DecisionLevelMax_mAP=0.385.pth" ]; then
    say "PANNs Cnn14_DecisionLevelMax weights (330 MB)"
    curl -L --fail -o "$P/Cnn14_DecisionLevelMax_mAP=0.385.pth.part" \
      "https://zenodo.org/records/3987831/files/Cnn14_DecisionLevelMax_mAP%3D0.385.pth?download=1"
    echo "70539c43c18b6a289b3199c503a82c5a  $P/Cnn14_DecisionLevelMax_mAP=0.385.pth.part" | md5sum -c --quiet
    mv "$P/Cnn14_DecisionLevelMax_mAP=0.385.pth.part" "$P/Cnn14_DecisionLevelMax_mAP=0.385.pth"
  fi
  if [ ! -f $P/class_labels_indices.csv ]; then
    curl -L --fail -o $P/class_labels_indices.csv.part \
      https://storage.googleapis.com/us_audioset/youtube_corpus/v1/csv/class_labels_indices.csv
    echo "68c0b5c199d6cc789852b144cc3ab500  $P/class_labels_indices.csv.part" | md5sum -c --quiet
    mv $P/class_labels_indices.csv.part $P/class_labels_indices.csv
  fi
  [ -e models/panns ] || ln -s weights/panns models/panns
fi

# ---------------------------------------------------------------- 4. 外部程序：LilyPond、sfizz_render
if want tools; then
  mkdir -p third_party/bin third_party/src
  if [ ! -x third_party/bin/lilypond ]; then
    say "LilyPond 2.26.0"
    curl -L --fail -o third_party/src/lilypond.tar.gz \
      https://gitlab.com/lilypond/lilypond/-/releases/v2.26.0/downloads/lilypond-2.26.0-linux-x86_64.tar.gz
    tar -xzf third_party/src/lilypond.tar.gz -C third_party
    ln -sf ../lilypond-2.26.0/bin/lilypond third_party/bin/lilypond
  fi
  if [ ! -x third_party/bin/sfizz_render ]; then
    say "building sfizz_render 1.2.3 (32-bit float output)"
    S=third_party/src
    [ -f $S/sfizz.tar.gz ] || curl -L --fail -o $S/sfizz.tar.gz https://github.com/sfztools/sfizz/releases/download/1.2.3/sfizz-1.2.3.tar.gz
    rm -rf $S/sfizz && mkdir -p $S/sfizz && tar -xzf $S/sfizz.tar.gz -C $S/sfizz --strip-components=1
    # 原版写 16 位整数 WAV：弱奏段落的量化噪声太近，混音前也没有余量。改成 32 位浮点
    python3 - $S/sfizz/clients/sfizz_render.cpp <<'PY'
import sys
p = sys.argv[1]; s = open(p).read()
s = s.replace('outputFormat.format = DR_WAVE_FORMAT_PCM;', 'outputFormat.format = DR_WAVE_FORMAT_IEEE_FLOAT;')
s = s.replace('outputFormat.bitsPerSample = 16;', 'outputFormat.bitsPerSample = 32;')
old = 'drwav_f32_to_s16(interleavedPcm.data(), interleavedBuffer.data(), 2 * blockSize);'
assert s.count(old) == 2, 'sfizz_render.cpp layout changed'
out, lines, i = [], s.split('\n'), 0
while i < len(lines):
    if old in lines[i]:
        i += 1
        out.append(lines[i].replace('interleavedPcm.data()', 'interleavedBuffer.data()'))
    else:
        out.append(lines[i])
    i += 1
open(p, 'w').write('\n'.join(out))
PY
    cmake -S $S/sfizz -B $S/sfizz-build -DCMAKE_BUILD_TYPE=Release -DSFIZZ_JACK=OFF -DSFIZZ_RENDER=ON -DSFIZZ_LV2=OFF \
      -DSFIZZ_LV2_UI=OFF -DSFIZZ_VST=OFF -DSFIZZ_AU=OFF -DSFIZZ_PUREDATA=OFF -DSFIZZ_SHARED=OFF -DSFIZZ_TESTS=OFF \
      -DSFIZZ_BENCHMARKS=OFF -DSFIZZ_DEMOS=OFF > $S/sfizz-cmake.log 2>&1
    cmake --build $S/sfizz-build --target sfizz_render -j "$(nproc)" > $S/sfizz-build.log 2>&1
    cp $S/sfizz-build/library/bin/sfizz_render third_party/bin/
  fi
  for p in ffmpeg fluidsynth; do
    command -v $p > /dev/null || [ -x third_party/bin/$p ] || echo "!! $p not found: sudo apt install $p (or put it in third_party/bin/)"
  done
fi

# ---------------------------------------------------------------- 5. 音源（约 4 GB）
if want soundlib; then
  mkdir -p soundlib
  for r in SalamanderGrandPiano karoryfer.emilyguitar karoryfer.growlybass karoryfer.big-rusty-drums; do
    [ -d soundlib/$r ] || { say "sample library $r"; git clone -q --depth 1 https://github.com/sfzinstruments/$r.git soundlib/$r; }
  done
  if [ ! -f soundlib/musescore-general/MuseScore_General.sf2 ]; then
    say "MuseScore_General.sf2 (violin)"
    mkdir -p soundlib/musescore-general
    # some proxies refuse HTTPS to this host: fall back to plain HTTP
    for proto in https http; do
      curl -L --fail -o soundlib/musescore-general/MuseScore_General.sf2 \
        $proto://ftp.osuosl.org/pub/musescore/soundfont/MuseScore_General/MuseScore_General.sf2 && break
    done
    [ -s soundlib/musescore-general/MuseScore_General.sf2 ] || { echo "!! MuseScore_General.sf2 download failed"; exit 1; }
  fi
  if [ ! -d soundlib/Virtual-Playing-Orchestra3/libs ]; then
    say "Virtual Playing Orchestra 3 (about 600 MB)"
    # 下载地址取自 http://virtualplaying.com/virtual-playing-orchestra/ ；链接失效时手动下载三个 zip 放进 soundlib/src/
    S=soundlib/src; mkdir -p $S
    [ -f $S/wave.zip ] || curl -L --fail -o $S/wave.zip "https://drive.usercontent.google.com/download?id=17bY90ybtA5CyNJMnQ4KK9i5YO3tCN7HR&export=download&confirm=t"
    [ -f $S/std.zip ]  || curl -L --fail -o $S/std.zip  https://virtualplaying.com/vp-downloads/Virtual-Playing-Orchestra3-3-standard-scripts.zip
    [ -f $S/perf.zip ] || curl -L --fail -o $S/perf.zip https://virtualplaying.com/vp-downloads/Virtual-Playing-Orchestra3-3-performance-scripts.zip
    for z in wave std perf; do unzip -q -o $S/$z.zip -d soundlib; done
  fi
fi

# ---------------------------------------------------------------- 6. 谱面日文字体
if want fonts; then
  for w in Regular Bold; do
    [ -f fonts/NotoSansJP-$w.otf ] || curl -L --fail -o fonts/NotoSansJP-$w.otf \
      https://github.com/notofonts/noto-cjk/raw/main/Sans/SubsetOTF/JP/NotoSansJP-$w.otf
  done
fi

say "done"
