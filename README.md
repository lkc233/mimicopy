<p align="center">
  <img src="site/assets/banner.jpg" alt="MimiCopy" width="820">
</p>

<h1 align="center">MimiCopy</h1>

<p align="center">
  <b>从歌曲音频生成乐队总谱，并改编为钢琴版与小提琴版</b>
</p>

<p align="center">
  <a href="https://lkc233.github.io/mimicopy/"><b>🎧 在线试听 Demo</b></a> ·
  <a href="https://www.bilibili.com/video/BV1Rq1LzwEMm/"><b>📺 B 站视频</b></a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="docs/TRANSCRIPTION.md">扒谱流程</a> ·
  <a href="docs/PIANO.md">钢琴改编</a> ·
  <a href="docs/DUO.md">小提琴 + 钢琴</a> ·
  <a href="docs/CHAMBER.md">弦乐 + 钢琴（三、四、五重奏）</a>
</p>

<p align="center">
  <img alt="license" src="https://img.shields.io/badge/license-PolyForm%20Noncommercial-e8622a">
  <img alt="python" src="https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12-1d1c22">
  <img alt="claude code" src="https://img.shields.io/badge/agent-Claude%20Code-e8622a">
  <img alt="lilypond" src="https://img.shields.io/badge/engraving-LilyPond-1d1c22">
</p>

---

**MimiCopy**（耳コピ，日语「扒谱」）是一个开源的扒谱与改编 Agent 框架。输入一首歌的音频，输出：

1. **乐队总谱**：主唱、和声、吉他、贝斯、鼓各声部的五线谱，标注和弦与歌词。
2. **改编谱**：按原曲配器逐小节改编的钢琴独奏版，以及小提琴与钢琴二重奏版。

每份谱都附带与原曲逐小节对齐的试听音频。

## 效果展示

用 MyGO!!!!!《春日影》实测：谱子和试听见 **[Demo 页面](https://lkc233.github.io/mimicopy/)**，曲谱同步视频（总谱、特效钢琴、小提琴 + 钢琴）见 **[B 站](https://www.bilibili.com/video/BV1Rq1LzwEMm/)**。

| 乐队总谱 | 钢琴版 | 小提琴 + 钢琴 |
|:---:|:---:|:---:|
| <img src="site/assets/score/p02.webp" width="260"> | <img src="site/assets/piano/p02.webp" width="190"> | <img src="site/assets/duo/p02.webp" width="190"> |
| 主唱、和声、吉他、贝斯、鼓<br>和弦名 + 日文歌词 | 按原曲配器逐小节还原 | 小提琴唱旋律<br>钢琴代替乐队 |

## 工作原理

开源模型负责测量：分轨、节拍、段落、和弦、各声部的音符与音高曲线、歌词时间。Claude 依据这些证据和乐理，判定最终写入谱面的每个音。

```
音频
 ├─ 分轨       BS-RoFormer：主唱 / 和声 / 吉他 / 贝斯 / 鼓 / 其他
 ├─ 分析       Beat This! 节拍 · SongFormer 段落 · BACHI + lv-chordia 和弦
 ├─ 转录       MuScriptor 乐器 · Transkun 钢琴 · GAME + RMVPE 人声 · 歌词下载并对齐到每个音拍
 ├─ 配器清单   PANNs + PE-A 给混音和各分轨打乐器标签 → Claude 判定每段有哪些乐器
 │
 ├─ Claude    分段并行判定每个音：对照音高曲线、音符模型、歌词、和弦、重复段 → 自查 → 全曲统稿
 │
 ├─ 总谱       量化到小节网格，LilyPond 排版，采样音源渲染试听
 └─ 改编       Claude 逐小节写钢琴版 / 小提琴 + 钢琴版 → 程序检查（音域、手型、和声、忠于原曲）→ 听 → 改
```

## 快速开始

需要：Linux、NVIDIA GPU（CUDA 12.4 驱动，显存 8 GB 以上）、[uv](https://docs.astral.sh/uv/)、[Claude Code](https://docs.claude.com/en/docs/claude-code/overview)。

### GPU 要求

**一张 8 GB 显存的 NVIDIA 显卡就能跑完整个流程**（CUDA 12.4 驱动）。各步骤按顺序执行，同一时间只有一个模型占显存，最大的是人声分离，峰值 6.7 GB。显卡越多、显存越大，乐器转录越快。

下表是在 H100 上处理一首 4 分钟的歌的实测数据（`nvidia-smi` 记录的单进程峰值，含 CUDA 运行环境本身的占用）：

| 步骤 | 模型 | 显存峰值 | 耗时 |
|---|---|---:|---:|
| 分轨·人声/伴奏 | BS-RoFormer 集成 | 6.7 GB | 89 s |
| 分轨·主唱/和声 | BS-RoFormer karaoke | 4.0 GB | 53 s |
| 分轨·6 轨 | BS-Roformer-SW | 3.2 GB | 43 s |
| 节拍 | Beat This! | 0.9 GB | 10 s |
| 段落 | SongFormer | CPU，不占显存 | 85 s |
| 和弦 | lv-chordia | 1.0 GB | 15 s |
| 人声音符（主唱、和声各一次） | GAME | 2.6 GB | 20 s ×2 |
| 人声音高曲线（主唱、和声各一次） | RMVPE | 1.7 GB | 23 s ×2 |
| 歌词对齐（主唱、和声各一次） | wav2vec2 CTC + Qwen3-ForcedAligner | 3.1 GB | 19 s ×2 |
| 乐器转录（每首 5～10 遍） | MuScriptor-large | 4.2 GB / 遍 | 每遍 1～5 min |
| 钢琴转录 | Transkun | 1.9 GB | 22 s |
| 配器清单·音频标签（混音、伴奏、各分轨及其左右声道，约 20 个来源） | PANNs + PE-A-Frame | 5.1 GB | 60 s |

**乐器转录是最耗时的一步**：混音、伴奏、各乐器分轨、左右声道分开的分轨各转一遍，钢琴分轨够响时再给配器清单转一遍，每首歌 5～10 遍。这几遍互不依赖，`run.py` 会按每张卡的空闲显存同时跑（每遍预留 5 GB，单卡最多 4 遍）：

- 多张卡（实测）：9 遍同时跑，乐器转录 7 分钟，第 0～4 步合计约 13 分钟
- 一张 24 GB 的卡（估算）：一次 4 遍，第 0～4 步合计约 15～20 分钟
- 一张 8 GB 的卡（估算）：一次一遍，第 0～4 步合计约 25～30 分钟

Claude 判定和改编的步骤（Claude Code workflow）不用本地 GPU。

```bash
sudo apt install ffmpeg fluidsynth cmake g++ unzip
git clone https://github.com/lkc233/mimicopy && cd mimicopy
./setup.sh        # Python 环境、模型、LilyPond、sfizz、音源、字体，约 40 GB
```

### 扒谱

```bash
N=mysong

# 1. 分轨、节拍、段落、和弦、转录，下载并对齐歌词；配器清单的测量（inv_tags 音频标签、inv_measure 逐小节测量）也在这一步
python3 pipeline/run.py song.flac --name $N --title "曲名" --artist "歌手"
#    有官方伴奏版（off vocal）时加 --inst 伴奏.flac：伴奏轨直接用它，乐器分轨也在它上面做，分轨里不会混进人声

# 1b. 配器清单：在 Claude Code 里运行 workflow pipeline/llm/inventory.js，参数 {root: 仓库目录, name: $N}
#     由 Claude 判定有几件乐器、各在哪个分轨哪个声道、哪些小节演奏
#     → work/$N/inventory.json、inventory.txt（中文摘要）、inventory/listen.mp3（试听）
#     目前只出清单和试听文件，后面的声部做法不变

# 2. 建小节网格（Claude 判定时要用到小节线）
.venv-mir/bin/python pipeline/score.py work/$N

# 3. 在 Claude Code 里运行 workflow，由 Claude 判定主唱、和声和乐器：
#    pipeline/llm/vocal_transcribe.js（主唱、和声）、pipeline/llm/inst_transcribe.js（乐器）
#    参数见 docs/TRANSCRIPTION.md 的「处理一首新歌」

# 4. 合入 Claude 的判定结果，排版并渲染试听
.venv-mir/bin/python pipeline/score.py work/$N
.venv-mir/bin/python pipeline/engrave.py work/$N     # → work/$N/score/score.pdf
.venv-mir/bin/python pipeline/render.py work/$N      # → score.mp3、compare.mp3（左原曲，右扒谱）
```

### 改编

```bash
# 1. 按曲式分段（输出给第 2 步的 workflow 当参数）
.venv-mir/bin/python pipeline/piano_build.py work/$N --sections   # 小提琴版：duo_build.py

# 2. 在 Claude Code 里运行 workflow，由 Claude 逐段写谱：
#    pipeline/llm/piano_arrange.js（钢琴版）、pipeline/llm/duo_arrange.js（小提琴 + 钢琴）

# 3. 拼接、排版并渲染试听
.venv-mir/bin/python pipeline/piano_build.py work/$N   # → piano.pdf、piano_sync.mp3
.venv-mir/bin/python pipeline/duo_build.py work/$N     # → duo.pdf、violin.pdf、duo_sync.mp3
```

试听后按反馈修改：运行 `pipeline/llm/piano_revise.js` 或 `duo_revise.js`。详见 [docs/PIANO.md](docs/PIANO.md)、[docs/DUO.md](docs/DUO.md)。弦乐加钢琴的室内乐改编（钢琴三重奏、四重奏、五重奏，可选还原式或自由改编）见 [docs/CHAMBER.md](docs/CHAMBER.md)。

## 项目结构

```
pipeline/          流程：run.py（第 0–4 步）、score.py、engrave.py、render.py、piano_build.py、duo_build.py
pipeline/llm/      Claude Code workflow 和判断原则（*_guide.md）
tools/             证据表、检查器、歌词下载与对齐等
docs/              各部分的设计文档
env/               每个 Python 环境的精确依赖
site/              Demo 网页
work/<歌名>/        每首歌的音频、中间结果、谱和试听（不进 git）
```

## 适用范围

- 歌词对齐和判断原则里的日语部分只适用于日语歌；其他步骤和语言无关。
- 判定和改编步骤通过 Claude Code 的 workflow 运行。

## 许可证

本项目采用 [PolyForm Noncommercial 1.0.0](LICENSE.md) 许可：可用于个人、学习、研究及非营利用途，不得用于商业用途。

用到的模型和音源各有许可，见 [docs/MODELS.md](docs/MODELS.md)。
