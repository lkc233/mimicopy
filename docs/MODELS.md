# 模型与工具

原则：只用开源、免费的模型和工具，不用付费 API，也不用只能在线使用的模型。每一步都选当前能下载到的最好的模型。唯一的例外是判定和改编用的大模型 Claude（通过 Claude Code 运行）。

`setup.sh` 会装好下面所有东西。

## 模型

| 步骤 | 选用 | 许可 |
|---|---|---|
| 分轨·人声/伴奏 | audio-separator `vocal_balanced` 预设（unwa BS-RoFormer Resurrection + Big Beta 6X 集成） | MIT（工具）/ 社区权重 |
| 分轨·主唱/和声 | audio-separator `bs_roformer_karaoke_frazer_becruily`，输入是上一步的人声轨 | MIT（工具）/ 社区权重 |
| 分轨·6 轨 | jarredou **BS-Roformer-SW**（人声、鼓、贝斯、吉他、钢琴、其他） | 社区权重 |
| 节拍/强拍 | **Beat This!**（CPJKU） | MIT |
| 段落 | **SongFormer**（ASLP-lab） | 代码 CC BY 4.0，依赖的 MuQ 权重 **CC BY-NC 4.0** |
| 和弦·主力 | **BACHI**（符号域，输入转录出的 MIDI） | MIT |
| 和弦·对照 | lv-chordia（音频域，大词汇量） | MIT |
| 多乐器转录 | **MuScriptor-large**（Kyutai） | 代码 MIT，权重 **CC BY-NC 4.0** |
| 钢琴转录 | **Transkun** | MIT |
| 人声转录 | **GAME** 1.0 large（openvpi） | 代码 MIT，权重未写明许可 |
| 配器清单·音频标签 | **PANNs** Cnn14_DecisionLevelMax（AudioSet 527 类，逐帧） | 代码（panns_inference）MIT，Zenodo 3987831 上的权重 CC BY 4.0（要署名，可商用） |
| 配器清单·文本提示标签 | **PE-A-Frame** base（Meta Perception Encoder Audio，逐帧音频–文本相似度） | 代码（perception_models）和权重都是 Apache-2.0 |
| 人声音高曲线 | RMVPE（SOME 自带的权重） | MIT |
| 歌词 | 从 **LRCLIB** 下载，不靠识别 | 接口免费、不用注册 |
| 歌词对齐 | `vumichien/wav2vec2-large-xlsr-japanese-hiragana` CTC 强制对齐 + Qwen3-ForcedAligner；注音用 MeCab + UniDic | Apache-2.0 |
| 歌词识别·后备 | Whisper large-v3，只在下载不到歌词时用 | MIT |
| 判定、改编 | Claude（Claude Code workflow） | — |

配器清单的标签没有用 Essentia 的乐器分类模型和 MAEST：它们是 CC BY-NC-SA 4.0，而 PANNs、PE-A 可以商用。

**商用**：MuScriptor 和 SongFormer（因为 MuQ 权重）是 CC BY-NC，不能商用；GAME 的权重商用前要向作者确认。下载的歌词有版权，只放在 `work/<name>/` 下，不进 git。

## 排版和音源

| 用途 | 选用 | 许可 |
|---|---|---|
| 五线谱 | LilyPond 2.26 | GPL-3.0 |
| 谱面日文字体 | Noto Sans JP | SIL OFL 1.1 |
| 渲染 | sfizz_render（输出改成 32 位浮点）、FluidSynth、ffmpeg | BSD-2 / LGPL / LGPL |
| 钢琴 | Salamander Grand Piano V3 | CC BY 3.0 |
| 吉他 | Karoryfer Emilyguitar | CC0 |
| 贝斯 | Karoryfer Growlybass | CC0 |
| 鼓 | Karoryfer Big Rusty Drums | CC0 |
| 小提琴 | MuseScore_General.sf2 | MIT |
| 弦乐、人声（用长笛代替） | Virtual Playing Orchestra 3 | 免费 |

## 运行环境

每个模型一个虚拟环境，互不干扰。PyTorch 都是 CUDA 12.4 的版本；装错版本不会报错，只会悄悄退回 CPU，非常慢。

| 环境 | 用途 |
|---|---|
| `.venv-sep` | audio-separator |
| `.venv-mus` | MuScriptor |
| `.venv-mir` | Beat This!、Transkun、lv-chordia、BACHI，以及流程里所有的 Python 脚本 |
| `.venv-sf` | SongFormer |
| `.venv-some` | RMVPE |
| `.venv-game` | GAME |
| `.venv-align` | 歌词对齐（transformers、MeCab、Qwen3-ASR） |
| `.venv-tag` | 配器清单的音频标签（`tools/inv_tags.py`）：PANNs（panns_inference）、PE-A（perception_models，需要 xformers） |

精确的依赖版本在 `env/<环境名>.txt`。模型代码克隆到 `models/`，权重放在 `models/weights/`，Hugging Face 上的模型第一次运行时自动下载。

## 已知问题和处理

- **MuScriptor 显存**：原版先按 fp32 把模型放上 GPU 再转精度，峰值超过 5.9 GB。`tools/muscriptor_lowmem.py` 先在 CPU 上转 bf16 再搬上 GPU，模型本身约 2.5 GB，`nvidia-smi` 实测单进程峰值 4.2 GB（含 CUDA 运行环境）。
- **MuScriptor 时间偏移**：默认会检测节拍并对齐小节线，输出比音频晚。流程里用 `--detect-tempo false` 拿原始时间，节拍由 Beat This! 定。
- **SongFormer** 在流程里固定用 CPU 跑（`setup.sh` 会给它的 `infer.py` 打一行补丁），一首 4 分钟的歌约 1.5 分钟，不占显存。在 GPU 上用 bf16 推理时，后处理会把 bf16 数据转成 numpy 而报错，不会输出结果。
- **GAME** 的切分是随机采样的，`tools/run_game.sh` 固定了随机种子，同一输入重跑结果相同。
- **Transkun、SongFormer、SOME** 需要 `setuptools<81`（还在用 `pkg_resources`）。
- **歌词**：只支持日语。LRCLIB 按歌名、歌手、时长（差 3 秒以内）匹配，找不到时退回 Whisper 识别，日志里会明确提示。
- **配器清单的标签**（`tools/inv_tags.py`）：PANNs 的权重 `Cnn14_DecisionLevelMax_mAP=0.385.pth` 和 AudioSet 类别表 `class_labels_indices.csv` 由 `setup.sh` 下载到 `models/weights/panns/`（`models/panns` 是指向它的软链接）。不 import `panns_inference` 包本身：它的 `__init__` 会用 wget 下载文件，所以按文件路径加载 `models.py`。PE-A-Frame（`facebook/pe-a-frame-base`，约 2.4 GB）第一次运行时从 Hugging Face 自动下载。torchcodec 要 FFmpeg 的动态库（`sudo apt install ffmpeg` 会装上）；导入失败时 `inv_tags.py` 放一个空的 `torchcodec.decoders`，因为这里只传波形、不解码文件。PE-A 任何一处失败都只记 `pea_error`，那一列显示"未用"，不影响其他步骤。一首 4 分钟的歌 20 个来源，PANNs + PE-A 在 H100 上约 60 秒，`nvidia-smi` 峰值约 5.1 GB（含 CUDA 运行环境）。AudioSet 的类别名按 CC BY 4.0 发布。
