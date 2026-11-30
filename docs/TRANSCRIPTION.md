# 扒谱框架

本框架适用于所有日语歌：输入一首歌的音频，得到多声部乐谱（主唱、和声、各乐器），并配上歌词。

日语的部分有两处：一是歌词的强制对齐，二是给大模型的判断原则，比如气声、元音清化、ん/っ/长音。其余步骤和语言无关。

每首歌自己的东西都放在 `work/<name>/` 里：音频、中间结果，以及那首歌由人耳确认过的例子。框架代码和判断原则不写任何具体歌曲。

模型选型和许可见 `MODELS.md`。扒谱之后的第 6–8 步（独奏钢琴改编）见 `PIANO.md`，小提琴与钢琴改编见 `DUO.md`。安装见仓库根目录的 `README.md`。

## 设计原则

1. **测量和判断分开。**
   - 程序只负责测量，并把证据并排列出来：分轨、音高曲线、音符模型、歌词对齐、和弦、段落。
   - 每个音最终写什么，由大模型结合乐理和证据判断，像人类扒谱者那样。
   - 不写规则去修正，因为规则太死板，换一首歌就不适用。
2. **歌词下载，不靠识别。** 只有下载不到时，才退回语音识别，并且在日志里明确提示。
3. **人耳是唯一的标准答案。** 听的人指出一个错，就做三件事：
   - 改数据；
   - 写进这首歌的 `ear_checks.md`；
   - 如果这是一类普遍现象，再把它提炼成通用原则，写进 `pipeline/llm/vocal_guide.md`。
4. **只用开源、免费的模型和工具。** 现在唯一的例外是判定步骤用的大模型（Claude），见文末"局限"。

## 总览

```
音频
 │  pipeline/run.py（一条命令，第 0–4 步）
 ├─ 第 0 步 预处理                      → mix.wav
 ├─ 第 1 步 分轨  人声/伴奏 → 主唱/伴唱；6 轨
 ├─ 第 2 步 节拍、段落
 ├─ 第 3 步 和弦（音频域）
 └─ 第 4 步 转录
     ├─ 乐器：MuScriptor（三种输入合并）、Transkun（钢琴）
     ├─ 主唱：GAME 音符 + RMVPE 音高曲线
     ├─ 伴唱：同上
     └─ 歌词：下载 → 切成音拍 → CTC 强制对齐
 │     （run.py 里随后：inv_tags 音频标签、inv_measure 逐小节测量 → inventory/）
 │
 │  pipeline/llm/inventory.js（Claude Code workflow）
 ├─ 第 1.5 步 配器清单：几件乐器、是哪件、在哪个分轨哪个声道、哪些小节 → inventory.json / inventory.txt
 │            （第 1 期：只出清单和试听文件，声部怎么做不变）
 │
 │  pipeline/llm/vocal_transcribe.js（Claude Code workflow）
 ├─ 第 4.5 步 大模型判定人声：分段转写 → 全曲统稿 → 细看复查 → 写文件
 │            先主唱，再伴唱（伴唱判定要参照已定的主唱）
 │
 │  pipeline/llm/inst_transcribe.js（Claude Code workflow）
 ├─ 第 4.6 步 大模型判定乐器（贝斯、吉他……）：全曲曲式 → 分段转写并自查 → 同组重复段统一 → 全声部检查
 │
 │  pipeline/score.py
 ├─ 第 5 步 网格、量化、合并、和弦、调性 → score.json / score.mid / score.txt
 │
 ├─ 输出：engrave.py → score.pdf；render.py → score.mp3、compare.mp3；
 │        vocal_listen.py → 人声对比试听文件
 │
 │  （扒谱确认后，见 PIANO.md）
 └─ 第 6–8 步 钢琴改编：piano_arrange.js 写谱 → piano_check.py 检查 → piano_build.py 出谱和音频
             （小提琴与钢琴：duo_arrange.js → duo_check.py → duo_build.py，见 DUO.md）
              → 听 → piano_revise.js 修改
```

## 处理一首新歌

```bash
N=mysong
# 1. 下载歌词
python3 pipeline/run.py song.flac --name $N --steps prep,lyrics --title "曲名" --artist "歌手"
#    下载不到时：--lyrics 歌词.lrc（有行时间更好）或 歌词.txt

# 2. 第 0–4 步（需要 GPU）
python3 pipeline/run.py song.flac --name $N

# 2b. 配器清单（第 1.5 步）：在 Claude Code 里运行 workflow，不用等人听
#    Workflow({scriptPath: "<repo>/pipeline/llm/inventory.js", args: {root: "<repo>", name: "<N>"}})
#    → work/$N/inventory.json、inventory.txt、inventory/listen.mp3（听的问题在 inventory/listen.txt）
#    已经跑过第 0–4 步的歌，先补测量：python3 pipeline/run.py work/$N/mix.wav --name $N --steps inv_tags,inv_measure

# 3. 先建一次网格，证据表要用到小节线
.venv-mir/bin/python pipeline/score.py work/$N

# 4. 大模型判定主唱：在 Claude Code 里运行 workflow
.venv-mir/bin/python tools/evidence_sheet.py work/$N --chunks       # 得到 chunks，例如 [[9,15],[16,23],...]
#    Workflow({scriptPath: "<repo>/pipeline/llm/vocal_transcribe.js",
#              args: {root: "<repo>", name: "<N>", part: "lead", chunks: [...]}})
#    → work/$N/notes/vocal_llm.json

# 5. 大模型判定伴唱：同一个脚本，part: "backing"
#    chunks 用 evidence_sheet.py work/$N --backing --chunks
#    → work/$N/notes/backing_llm.json

# 5b. 大模型判定乐器（主唱判定之后做：它要用主唱来认出漏进乐器分轨的人声）
#    Workflow({scriptPath: "<repo>/pipeline/llm/inst_transcribe.js",
#              args: {root: "<repo>", name: "<N>", parts: ["bass", "guitar"]}})
#    parts 用 score.txt 里的声部名；吉他被 multi_lr 拆开时写 "guitar_L", "guitar_R"
#    → work/$N/notes/<part>_llm/<起>-<止>.json

# 6. 出谱、出音频、出对比试听
.venv-mir/bin/python pipeline/score.py work/$N
.venv-mir/bin/python pipeline/engrave.py work/$N
.venv-mir/bin/python pipeline/render.py work/$N
.venv-mir/bin/python tools/vocal_listen.py work/$N work/$N/vocal_ab/v1             # 主唱 vs 人声轨
.venv-mir/bin/python tools/vocal_listen.py work/$N work/$N/vocal_ab/bk1 --backing  # 伴唱 vs 伴唱轨
.venv-mir/bin/python tools/vocal_listen.py work/$N work/$N/inst_ab/B --part bass   # 贝斯 vs 贝斯分轨（吉他同理）

# 7. 听，指出错误 → 改，写进 work/$N/ear_checks.md → 必要时重跑第 4/5 步 → 回到第 6 步

# 8. 扒谱确认后，做钢琴改编：见 PIANO.md 的"操作步骤"；小提琴与钢琴改编见 DUO.md
```

`run.py` 的每一步都会先看输出文件：已经存在就跳过，所以失败了直接重跑即可。要强制重做某一步，加 `--steps 步骤名 --force`。各步日志在 `work/<name>/logs/`。

## 第 0–4 步：测量（`pipeline/run.py`）

| 步骤名 | 工具 | 产出（相对 `work/<name>/`） |
|---|---|---|
| `prep` | ffmpeg，转成 44.1 kHz 双声道 | `mix.wav` |
| `sep_vocal` | audio-separator `vocal_balanced` 集成（BS-RoFormer） | `sep/vocals.wav`、`sep/instrumental.wav` |
| `sep_lead` | `bs_roformer_karaoke_frazer_becruily`，输入人声轨 | `sep/lead.wav`（主唱）、`sep/backing.wav`（伴唱及其他剩余） |
| `sep_sw` | BS-Roformer-SW | `sep/sw/{vocals,drums,bass,guitar,piano,other}.wav` |
| `beat` | Beat This! | `beat/beats.tsv` |
| `struct` | SongFormer（在 CPU 上跑） | `struct/mix.json`（段落标签） |
| `chord_audio` | lv-chordia | `chord/lv.json` |
| `vocal` | GAME 1.0 large（`tools/run_game.sh`，固定随机种子），输入主唱轨 | `notes/lead_game.mid/.csv` |
| `vocal_f0` | RMVPE（`tools/vocal_f0.py`），每 10 ms 一个值 | `notes/lead_f0.npy` |
| `backing` | GAME，输入伴唱轨 | `notes/backing_game.mid/.csv` |
| `backing_f0` | RMVPE，输入伴唱轨 | `notes/backing_f0.npy` |
| `lyrics` | LRCLIB 下载（`tools/fetch_lyrics.py`） | `lyrics.lrc` 或 `lyrics.txt` |
| `lyric_align` | MeCab + UniDic 转假名并切成音拍，再用 wav2vec2 日语假名模型做 CTC 强制对齐（`tools/lyric_align.py`） | `notes/lyrics_align.json` |
| `backing_lyric_align` | 歌词里括号（…）中的句子是和声自己唱的词：只对齐这些句子，对的是伴唱轨（`lyric_align.py --only-parens`）。歌词没有括号句时跳过 | `notes/backing_lyrics_align.json` |
| `multi` / `multi_inst` / `multi_stems` | MuScriptor-large，输入分别是混音、伴奏、各乐器分轨 | `notes/*_muscriptor.mid` |
| `multi_lr` | 左右声道相关系数低于 0.8 的分轨（吉他、other），左右声道各自跑一次 MuScriptor | `sep/sw/<分轨>_L.wav` `_R.wav`、`notes/stem_<分轨>_L/_R_muscriptor.mid` |
| `inv_tags` | PANNs + PE-A-Frame 逐帧标签（`tools/inv_tags.py`，`.venv-tag`，GPU）。失败不中断，标签列显示"未用"。同时给钢琴分轨跑一次 MuScriptor 探针，只给清单看乐器标签 | `inventory/tags.npz`、`notes/probe_piano_muscriptor.mid` |
| `inv_measure` | 逐小节、逐段落、全曲的响度、声道相关、标签、MuScriptor 标签分布、跨分轨相关（`tools/inv_measure.py`，CPU）。`tags.npz` 或探针比它新时重做 | `inventory/measure.json` |
| `piano` | Transkun（钢琴分轨太轻时跳过） | `notes/piano_transkun.mid` |

几点说明：

- **为什么要分主唱和伴唱：** 不分的话，只有伴唱在唱的段落会被当成主旋律。
- **`backing.wav` 里不只有伴唱：** 还有主唱漏进来的声音、主唱的混响尾巴，偶尔还有乐器漏音。这些由第 4.5 步排除。
- **歌词对齐：** 有 `.lrc` 时按每行的时间窗口分别对齐，比整首一起对更稳。CTC 的动态规划部分放在 CPU 上算，因为 torchaudio 的 CUDA 实现在 torch 2.6 上会崩。这部分计算量很小，不影响速度。
- **乐器为什么跑三次：** 同一个模型跑三种输入，每次都会漏掉一些别的输入能找到的音，第 5 步把三次的结果合并。
- **`inv_tags`、`inv_measure` 的位置：** 在 STEPS 里排在 `multi_inst` 之后，实际在所有 MuScriptor 运行结束后、`piano` 之前执行，因为测量要读各分轨的运行结果。`--until inv` 跑完 `inv_measure` 就停。钢琴探针不叫 `stem_piano_*`，因为 `build_parts` 会读那个名字。
- **为什么要拆左右声道：** 乐队常把两把同类乐器分别放在左右，最典型的是两把节奏吉他。它们会被分到同一个分轨里，弹的和弦相同但按法不同。合在一起转写，两把的音会叠在一起，比如一格里出现 7–8 个音；三次转写的结果也很不一致，因为模型每次听到的组合不同。判断方法是看左右声道的相关系数：只有一件乐器在中间时接近 1，两件乐器左右分开时明显偏低。实测一首双吉他的歌，吉他分轨整首是 0.39，只有一把吉他的段落是 0.99。低于 0.8 就拆成 `<分轨>_L` 和 `<分轨>_R` 两个声部。

## 第 1.5 步：配器清单（`pipeline/llm/inventory.js`）

分轨只有 6 轨，一轨里常常不止一件乐器（`other` 最典型），一件乐器也可能分散在几轨、或者只在一个声道。这一步先回答"这首歌有几件乐器、各是什么、从哪个分轨哪个声道来、哪些小节在演奏"，写成 `inventory.json`。第 1 期只出清单、证据和试听文件：`build_parts`、已有的 MIDI 和 `_llm` 结果都不动，声部还是原来的做法。接口约定见 `INVENTORY.md`，设计见 `INVENTORY_PLAN.md`。

### 测量与证据表

```bash
.venv-mir/bin/python tools/inv_sheet.py work/<name>                  # 每段一张表；--sec i j 只看第 i..j 段，--all 显示安静的来源，--full 全部列
.venv-mir/bin/python tools/inv_sheet.py work/<name> --src other.L --bars 1 20   # 一个来源逐小节
.venv-mir/bin/python tools/inv_sheet.py work/<name> --cross           # 跨来源的 chroma / 起音相关
.venv-mir/bin/python tools/inv_sheet.py work/<name> --sources         # 来源、文件、MuScriptor 运行
```

来源依次是 `mix`、`inst`、6 个分轨，以及每个双声道分轨的 `<分轨>.L`、`<分轨>.R`（在内存里切，不读写 `sep/sw/*_L.wav`）。主要的列：

| 列 | 内容 |
|---|---|
| `dB` `pk` `act` | 平均响度、最响 10% 帧的响度（都相对整首混音的平均功率），以及高于 −40 dB 的帧所占比例 |
| `lrW` `lrC` `pan` `side` | 左右声道波形相关、chroma 相关、左右能量差、侧声道响度。`lrW` 低而 `lrC` 高是一件宽声场乐器；两者都低是左右两件乐器；两者都高是一件居中的乐器 |
| `PANNs` | AudioSet 标签前几名（只看乐器相关的类别；`Music`、`Musical instrument` 几乎每帧都有，不列） |
| `PE-A(z)` | 词表里每件乐器的文本提示和音频的相似度，在同一来源同一小节里对各乐器做 z 分数（零样本排名：最像哪几件） |
| `MuScriptor` | 这个来源的 MuScriptor 运行里各乐器标签所占比例，括号里是音符数。分轨的运行常常整首只有一个标签，显示为 `=<标签> (n)`：那只是分轨的音色大类，不能当作这一段的证据 |
| cross | 两个不同分轨之间（取相关最高的分轨 / 声道组合），只在两者都响的小节上算的 chroma、起音、响度包络相关和响度差 |

### 判断与自查

- 判断原则 `pipeline/llm/inventory_guide.md`：一件乐器 = 一个演奏者或一个声部，不是一个分轨；至少要两类独立证据（标签一类，音符或信号测量一类）；只能用词表 `pipeline/inventory_vocab.json` 里的名字，词表里没有的写 `unlisted` 加 `nearest`；拿不准的写 `listen` 问题。
- 自查 `tools/inv_check.py work/<name> [文件] [--txt]`：格式、词表、左右配对、覆盖（每个响的来源在每段都要有乐器或残留认领）、「## 配器」人耳规则、`heard`、id 不丢；警告另有：连续几小节响却没人认领（`gap`）、左右关系和乐器条目或 lrW / lrC 对不上（`kind`）、两件乐器共用一个声道却没说怎么区分（`twoinone`）、测量之后音符模型的运行变了（`stale`）。最后一行是 `SUMMARY`。`--txt` 生成中文的 `inventory.txt`，这个文件不手写。
- 试听 `tools/inv_listen.py work/<name>`：`inventory/listen.mp3`（每段不超过 8 秒，段间有提示音；先放待听的问题，再放每件乐器最响的一段、进入处、"不演奏"的一段，再放各分轨每种左右关系的 L / R / LR），`residual_<分轨>.mp3`（去掉已认领的声道和小节后剩下的部分），`listen.txt` 列出每段在试听文件和原曲里的时间。

### 流程与人耳纠正

workflow 的阶段：Prepare（旧的 `inventory.json` 存为 `inventory/prev.json`）→ Draft（1 个 agent 写 `inventory/draft.json`）→ Review（每 2–3 段一个 agent，写 `review_<i>-<j>.json`）→ Merge（写 `inventory/merged.json`）→ Check（`inv_check --txt`，通过了才把 merged.json 改名为 `inventory.json`；不过就再 Merge 一次，最多 2 轮，仍不过时 `inventory.json` 保持原样）→ Listen。

流程不等人听。听出错误时写进 `work/<name>/ear_checks.md` 的「## 配器」一节，一行一条，然后重跑 workflow：

```
+ <乐器>: <分轨> <声道> <小节>        这件乐器在这些小节从这个分轨声道出来
- <乐器>                              没有这件乐器
- <乐器>: <小节>                      这些小节它不演奏
= <乐器>: <分轨> <声道>+<分轨> <声道> [stereo_one|two|one|mixed]   这些来源是同一件乐器
<分轨> <小节>: stereo_one|two|one|mixed                            这些小节左右声道的关系
```

这些行和 `heard: true` 的乐器是标准答案，workflow 必须满足，不能改。

### 在 score.txt 里的显示

有 `inventory.json` 时（格式不对的会被忽略并给出警告，不会让 score.py 出错），`score.py` 只加显示，声部、MIDI 和统计都不变：开头列出清单和"声部 → 清单乐器"的对应；某小节声部有音、但对应的乐器在清单里不演奏，这一行第一个字符是 `!`（疑似串音）；清单说在演奏、声部却没有音，加一行 `~ <声部> (no notes; inventory: <id>)`（疑似漏音）。`score.json` 多一个 `inventory` 字段，原样复制清单。没有清单时什么都不加。

## 第 4.5 步：大模型判定人声

### 证据表 `tools/evidence_sheet.py`

```bash
.venv-mir/bin/python tools/evidence_sheet.py work/<name> <起始小节> <结束小节>   # 每个 16 分音符格一行
.venv-mir/bin/python tools/evidence_sheet.py work/<name> --fine <起> <止>       # 每 20 ms 一行
.venv-mir/bin/python tools/evidence_sheet.py work/<name> --chunks               # 把有人声的段落切成不超过 8 小节的块
# 以上都可以加 --backing：改为看伴唱轨，并多一列该格主唱已判定的音
```

每格一行：

```
小节:格  时间  和弦  音量  音高曲线（一格分三段，音名+音分）  音符模型（> 起音 / | 延续）  歌词音拍（? = 对齐无声学依据）
```

`--fine` 模式每 20 ms 一行，列出音高、音量和"嘶声比"。嘶声比是 4 kHz 以上能量的占比：辅音和气声时高，元音时低。这一模式用来看快速段落里，音高在哪里停稳、在哪里被辅音打断。

证据表只负责把事实列出来，不做任何判断。

### 判断原则 `pipeline/llm/vocal_guide.md`、`pipeline/llm/backing_guide.md`

这两份是通用的判断原则，和具体歌曲无关，所有 agent 都要先读。下面是要点。

**各类证据可信到什么程度：**
- **音高曲线**是对声音的如实测量，但声音不等于谱。歌手会从下面滑进一个音、唱过头再回来、尾音下滑、带颤音。要写的是音高停稳的地方，不是平均值。
- **测不出音高，不等于没有音。** 气声和日语的元音清化没有声带振动，任何检测器都测不出音高，但它们仍然是一个音。元音清化指 i、u 夹在清辅音之间或位于句末时不发声，例如し、す、き、く、ち、つ、ひ、ふ。
- **音符模型**：起音位置基本可靠。但它会漏掉气声，会把滑音拆成几个短音，偶尔差半音。
- **歌词对齐**：会给每个音拍单独一格，包括 ん、っ 和长音。这是对齐器的做法，不代表旋律上真有这么多音。
- **重复段**是最有力的音乐证据。

**七类判断：**
1. **测不出音高的音拍。** 有歌词就是一个音；没有歌词、只有音量的，是换气，不写音。音高的依据按优先级：
   1. 同一句旋律在别处唱出声时，这个位置的音高；
   2. 和弦与旋律走向；
   3. 最后才参考相邻的音。

   **不能直接照抄相邻的音。**
2. **ん、っ、长音**：音高和前一个元音相同时，属于前一个音。只有音高变了，或者明显重新起音，才另起一个音。
3. **连唱**：元音接元音、音量不掉、停在同一个音高上的两个音拍，写成一个音。中间有辅音、各自重新起音的，即使同音也写成两个音。
4. **滑音、冲过头、尾音下滑**：大约 100 ms 以内的偏离，没有停稳，也没有重新起音，属于它所在的那个音。
5. **一个音节一个音**：同一个音拍里的转音、滑音、短花腔，都写成一个音。取这个音节的主干音高，依据是：停留最久的音、落在拍上的音、和弦音，以及重复段里同一处的音高。这是听的人定的：音节里的转音拆开写，谱面看着琐碎，听起来也不对。不同音拍之间的快速级进照常各写各的音，不能并成同一个音高。例外是自成旋律的长花腔，比如几拍长的"啊"，或者伴唱没有歌词的旋律线，这些保留原来的音。
6. **和弦与调性**：强拍上的长音通常是和弦音。调外音要看是真的停在那个音上，还是只是经过。
7. **一致性**：重复的乐句应该写得一样。除非两处的证据明显不同，那就是歌手的真实变化，保留不同。

**伴唱另外的要求：**
- 排除主唱漏进来的声音、混响尾巴和乐器漏音。
- 每个音标一个角色：`harmony`（和声）、`unison`（与主唱同音或差八度，只是加厚）、`solo`（主唱不唱时伴唱单独唱）。
- 测音高的工具只能跟住一个声部，所以只写最响的那一条线。

### 每首歌由人耳确认的例子 `work/<name>/ear_checks.md`

格式是每条写清楚：位置、正确判定、证据，以及对应原则的编号。agent 把这些当作这首歌的标准答案直接采用，同时用它们来校准全曲同类情况的判断。

一个例子如果说明的是普遍现象，就提炼成原则，写进 `vocal_guide.md`。比如"不能照抄相邻的音"，就来自某首歌开头气声的音被写错。

### 流程 `pipeline/llm/vocal_transcribe.js`

参数是 `{root, name, part: "lead" | "backing", chunks}`。分四个阶段：

1. **分段转写**：每个块一个 agent，约 8 小节，前后各多看 1 小节。它读证据表，写出这一块里起始的音，同时给出是否确定和理由。
2. **全曲统稿**：一个 agent 做五件事：
   - 理出曲式，即哪些小节重复了哪些小节；
   - 重复段读法不一致时，把两处的证据都调出来判断，只改判错的地方；
   - 检查块与块的接缝；
   - 复查标了不确定的音；
   - 检查不合理的大跳、孤立的调外音，以及成串的半音阶短音。
3. **细看复查**：每块一个 agent，用 20 ms 视图，结合曲式，专门复查三类最容易错的地方：
   - 快速的短音和同音相邻：两个音拍是否被错并成了同一个音高；
   - 一个音拍被拆成了几个音（转音、滑音），应当并成一个；
   - 测不出音高的音。
4. **写文件**：写到 `notes/vocal_llm.json` 或 `notes/backing_llm.json`。原来的文件先备份为 `*_prev.json`。

结果文件的格式：

```json
{"notes": [[小节, 格, 时值格数, "音高", "歌词", 是否确定(, "角色")], ...],
 "doubtful": [...], "changes": [...], "changes_review": [...], "form": "曲式"}
```

只想针对某一类问题重查时，不必整套重跑。可以用同样的写法另起一个小 workflow，比如"只重判测不出音高的音"，处理完写回同一个文件。

## 第 4.6 步：大模型判定乐器

乐器声部经过两道机器：先分轨，再由 MuScriptor 转成音符，而且跑了三次（混音 M、伴奏 I、本声部分轨 S）。每一道都有固定类型的错误。只靠"合并三次结果，再去掉分轨里没能量的音"这种规则修不好，因为规则一次只看一个音、一个地方。这一步让大模型同时看到所有证据和整首歌，像扒谱的人那样判断乐器到底弹了什么。

### 证据表 `tools/inst_sheet.py`

```bash
.venv-mir/bin/python tools/inst_sheet.py work/<name> <声部> <起> <止>   # 每格一行
.venv-mir/bin/python tools/inst_sheet.py work/<name> <声部> --chunks     # 这个声部有音的段落
.venv-mir/bin/python tools/inst_sheet.py work/<name> --form              # 每小节一行：和弦、主唱、歌词、最像的其他小节
```

每格一行，从左到右是：

| 列 | 内容 |
|---|---|
| `notes` | 在这一格起音的音、时值，以及三次结果里哪几次找到了它（`MIS` 表示三次都有） |
| `stem` | 本声部分轨在这一格最强的几个半音峰值，以最强峰为 0 dB。`+` 表示新的起音，`h` 表示它是下面某个更强的音的泛音 |
| `voc` | 这时主唱和伴唱在唱的音。乐器写了同一个音高的，可能是人声漏音 |
| `K` `S` | 底鼓、军鼓。贝斯分轨里漏进的底鼓会变成短促的低音 |

左右拆开的声部（比如 `guitar_L`）：
- S 列和 `stem` 列只看本声道；M 和 I 是在混音上跑的，两把乐器都听得到。
- 每个候选音后面多一个数字，表示它在本声道比另一声道强多少 dB。弱 6 dB 以上的，多半是另一把乐器的音。

`inst_check.py` 对和人声同音的音，还会报两项：
- 本声部分轨在这个音高上的能量比主唱弱多少 dB；
- 两者响度起伏的相关系数。

分离残留的人声通常比人声本身弱 10–30 dB，而且响度跟着人声起伏。能量和人声差不多，或者起伏不跟着人声的，是乐器自己弹的同音。

### 判断原则 `pipeline/llm/inst_guide.md`

分轨和转音符这两道工序的常见错误（下面编号和 `inst_guide.md` 一致）：
1. **人声漏进乐器分轨**：乐器声部里出现了主唱的旋律。
2. **乐器分轨之间串音**：吉他的低音跑进贝斯；贝斯的泛音跑进吉他；底鼓跑进贝斯。
3. **八度错误**：贝斯最常见。也会出现同时写两个八度的情况。
4. **泛音幽灵**：大音上方八度、十二度处多出来的音。
5. **延音和重新起音混淆。**
6. **漏音**：分轨被人声盖住，或者本来就弱的地方，音会丢。
7. **两件乐器左右分开**：看声道之间的能量差，判断一个音属于哪一件。两件乐器常弹同样的和弦，但按法不同，各写各的。
8. **两件同类乐器合在一个声部里**：比如节奏吉他和主音吉他。

音乐上的证据有三类：
- **重复段**：乐队在重复段基本弹得一样。这是最有力的证据，但真实的变化要保留，比如第一段主歌更稀、段尾加花。
- **贝斯的弹法**：单音，强拍弹根音，常和底鼓对齐。
- **吉他的弹法**：按和弦把位分解或扫弦，单手按得到。

写下的每个音都必须在某次结果或分轨频谱里有依据，不能凭空添。补回的漏音一律标成不确定。

### 自查 `tools/inst_check.py`

```bash
.venv-mir/bin/python tools/inst_check.py work/<name> <声部> <段落文件>    # 或 --all，加 --quiet 只看问题
```

报告这几类情况：
- 三次结果都有、分轨也有能量，却被删掉的音；
- 三次结果都没有、分轨也没有能量的音，即没有依据；
- 和主唱同时起音、同音高的音；
- 超出乐器音域的音；
- 不合乐器弹法的情况，比如单手音太多，或者贝斯出现非五度、非八度的双音。

最后一行是汇总。工具只报告，不做判断。

### 流程 `pipeline/llm/inst_transcribe.js`

参数是 `{root, name, parts}`。分四个阶段：
1. **曲式**：一个 agent 读 `--form` 表和 `score.txt`，把全曲切成连续的段落（每段 4–12 小节）。同一段音乐的几次出现归为一组，并且逐小节对齐。
2. **分段转写**：每个声部、每个段落一个 agent，并行。段落超过 10 小节的再切开。它会同时看同组其他几次出现的证据，写出 `notes/<声部>_llm/<起>-<止>.json`，再用 `inst_check.py` 自查。开始前，旧的结果目录会改名为 `*_prev`。
3. **重复段统一**：每个声部、每组重复段一个 agent。它逐小节比较几次出现。不一致的地方，把每处的证据都调出来判断：是乐队真实的变化，就保留；是某一处判错了，就只改错的那一处。
4. **检查**：每个声部一个 agent，用 `--all` 查格式和段落接缝。

段落文件的格式：

```json
{"bars": [起, 止], "notes": [[小节, 格, 时值格数, "B2 F#3", 是否确定], ...], "remarks": "..."}
```

## 第 5 步：量化与合并（`pipeline/score.py`）

1. **小节网格**：对拍点间隔做聚类，推出拍号和每小节的格数，例如 6/8 每小节 12 格，4/4 每小节 16 格。
2. **各声部落到网格上**：
   - **主唱**：优先用 `vocal_llm.json`。没有时，退回 `pipeline/vocal.py` 的规则修正，加上 `pipeline/theory.py` 的重复段投票。这是没有大模型判定时的后备。
   - **伴唱**：优先用 `backing_llm.json`，并去掉 `unison` 的音。没有时，直接用 GAME 的结果。
   - **钢琴**：用 Transkun 的结果。
   - **其他乐器**：有 `notes/<声部>_llm/` 时，用大模型的判定（覆盖到的小节）。没有时，用 MuScriptor 三种输入合并后的结果，再去掉在分轨里该音高上没有能量的音。
   - **配器清单里的声部**（有 `inventory.json` 时）：没有 `notes/<声部>_llm/` 的声部直接用它那一轨的 MuScriptor 结果。落格之前先校正起音时间：音符模型会把慢起音（弓弦、铺底）报在声音刚开始的地方，比听到它响起来的时刻早几十毫秒，连奏的段落早得更多，不校正的话一部分音会落到前一格。做法是对每个音在分轨里找它那个音高的能量升得最快的时刻（`evidence.Stem.rise`），取前后两小节内的中位数作为这一段的滞后量（`attack_lag`），把音符挪过去再落格。起音清楚的乐器滞后量接近 0，不受影响。只有一个来源分轨的声部才这样做；否则退回全曲统一的偏移量（`onset_bias`）。
3. **和弦与调性**：和弦有三个来源，lv-chordia、BACHI（基于转录出的 MIDI）和音级统计。三个来源并列保留，再据此判调。
4. **输出**：
   - `score/score.json`：全部信息；
   - `score/score.mid`：速度跟着原音频走，和 `mix.wav` 同步；
   - `score/score.txt`：按小节排的文本，是第 6 步钢琴改编的输入；
   - `score/grid.json`。

## 输出与试听

| 命令 | 产出 | 说明 |
|---|---|---|
| `pipeline/engrave.py` | `score/score.ly` → `score.pdf` | LilyPond 排版。标题和歌手取自 `meta.json`（`run.py --title --artist` 时写入）。主唱和伴唱谱表下面各配两行歌词：上一行是原文，汉字放在它读音的第一个音下，后面拉延长线；下一行是小字振假名。原文和读音的对应由 `score.py` 根据歌词对齐结果算出，写入 `score.json` 的 `lyrics_text`。字体是 `fonts/NotoSansJP-Regular.otf`（Noto Sans JP，SIL OFL 1.1，从 github.com/notofonts/noto-cjk 下载，不放进 git；缺字体时退回罗马音）。伴唱单独一行谱表。钢琴（以及音域跨两个谱号的声部）排成大谱表，每只手按演奏的写法记：同时按下的音是一个和弦，长短相差不到一拍的统一成最长的；和弦写到这只手的下一个和弦或小节线为止；比下一个和弦早一格放开的写满，只有一格长而后面有空的写成两格，更长的休止保留；比下一个起音多按住一拍以上的音（分解和弦下的低音、动的内声部上的旋律音）放进第二声部，按音高决定它在上还是在下，会和另一个声部交叉的留在和弦里；没有按住音的小节只写一个声部；落在半拍上、刚好一拍长的音写成一个音符而不是两个连起来的半拍。这些只影响谱面，MIDI 和渲染用演奏的时值。`--marks 文件.json` 另出一份复查用的 `score/score_marked.pdf`（不动 `score.pdf`）：清单里每条 `{part, bar, slot, pitch, label, color}` 在该声部那一小节上方加一个带框的编号，并把指定的音涂成红色或蓝色，用来把要人耳确认的地方标在谱上 |
| `pipeline/render.py` | `score/score.mp3`，以及 `compare.mp3`（左声道原曲，右声道渲染） | 采样音源渲染，各声部同时渲染 |
| `tools/vocal_listen.py` | `vocal_ab/<名字>_vs_vocal.mp3`（左声道人声轨，右声道谱） | 每次修改后用来对比试听；加 `--backing` 改为对比伴唱 |

试听时人声用钢琴音色：每个音都有清楚的起音，音高明确，便于对照。

## 辅助检查

- **`tools/vocal_residual.py work/<name> [backing]`**：把谱和音高曲线逐帧对照，列出"声音停稳在某个音高上，但谱里写的不是这个音或者没写"的地方。它只列位置，供复查参考，不做判断。剩下的大多是 100 ms 左右的滑音，测量本身分不出是滑音还是转音，要靠人耳。
- **`tools/vocal_fix.py work/<name>`** 和 **`pipeline/llm/vocal_fix.js`**：主唱判定之后的定点修正。`--suspects` 列出可疑的段落（声音稳定停在某个音高上却和谱差 80 音分以上或谱上是休止；音符起点离歌词对齐的起点超过 1.5 格），`--plot A B` 把一段画成图（音高曲线、谱上的音、每个音拍的起点、响度），大模型看图改这几小节，`--apply` 写回 `vocal_llm.json`（原文件留作 `vocal_llm.before_fix.json`）。流程不给 `ranges` 参数时多一步：先由一个 agent 把整条旋律当乐谱通读（`--sheet`：每小节的段落、和弦、音和歌词），按乐理挑出可疑处，最多 12 段——重复段里和另几遍不一样的音高或起点、和和弦冲突又不解决的长音、突兀的大跳、整句偏一格的节奏；这些段落再照常看图核对，并和指明的重复段的图对照。乐理上的怀疑只是线索，图上显示唱的就是谱上写的就不改（调外的经过音、歌词不同带来的节奏差别常常是真的）。同一小节有多个修正文件时后写的生效。
- **`tools/part_review.py work/<name> <声部>`**：乐器声部的复查表。每小节列和弦、主唱、这个声部的音，每个音标出分轨里整个时值内有没有能量（`?` 弱，`??` 没有），再列出谱上没有音能解释的能量。用法是先读表找乐理上不合理的地方（和和弦或别的声部冲突、重复段不一致、一串音整体偏在后半拍、超出音域），再逐条用音频证据核对，证据支持才改。只凭乐理改会把真的音改掉。`--probe 小节 音高...` 细看一小节：列出这几个音高在前后三小节每一格的能量，以及能量升起的位置，用来分辨"到底是哪个音、从哪一格开始"。
- **`pipeline/llm/part_review.js`**：把上面的复查做成流程。参数 `{root, name, part, bars: [[a, b], ...]}`，每段约 24 小节、在段落开头处切开，每段一个 agent。agent 按 `pipeline/llm/part_review_guide.md` 办：先按乐理列可疑处，再用 `--probe` 逐条量，够得上证据门槛的才改（删音、改音高、挪位置、补音各有门槛），量不出结论的不改，记进 `open` 留给人耳。改动写在 `work/<name>/part_fix/<声部>/AAA-BBB.json`，每条附上决定它的数字。之后 `tools/part_review.py work/<name> <声部> --apply` 汇总成 `notes/<声部>_fix.json`，`score.py` 每次生成总谱时套用（声部重建后对不上的修改会被跳过并计数）。一段约花 7 万 token。
- **复查机器直出的长音声部时先查时间，再查音。** 实测弦乐的 MuScriptor 结果在整个时值内几乎都有能量（1500 多个音里只有 3 个没有），可见的错主要是起音位置偏早；按第 5 步的起音校正之后，落在十六分后半拍上的音从四分之一降到 4%，准确率和召回率同时略升。
- **Basic Pitch**（`.venv-bp`）：复音转写，用来检查伴唱是否同时有第二个声部。

## 局限

1. **大模型并不听音频，只读测量的数字。** 气声测不出音高，"滑音还是转音"测量也分不清，这些地方只能靠上下文推理。推理依据错了，结果就会错，所以 `ear_checks.md` 和判断原则写得准不准，直接决定结果。
2. **判定步骤用的是 Claude。** 它要在 Claude Code 里用 Workflow 工具启动，不是开源模型，也还不能用一条命令跑完。以后可以换成本地开源大模型，并直接调用同一份判断原则。
3. **伴唱只能扒一条线。** 测音高的工具一次只能跟一个声部。
4. **分离可能出错。** 主唱的个别乐句可能被分到伴唱轨。伴唱判定会把这种情况标成 `solo` 并加说明，需要人工确认后再移回主唱谱。
5. **网格精度。** 现在以 16 分音符为最小单位，比它更快的装饰音只能并进相邻的格。
6. **只支持日语。** 歌词对齐模型和判断原则里关于日语的部分（音拍、元音清化、ん/っ）都只适用于日语。换别的语言，要替换对齐模型和这部分原则。
7. **大模型判定会把长音乐器扒差（待解决）。** 实测一首钢琴加弦乐的抒情歌：弦乐分轨很干净，MuScriptor 原始转录的召回率 .85、准确率 .92，经大模型判定后召回率降到 .77（准确率 .96），听起来比原始转录差。可能的原因都在 `pipeline/llm/inst_guide.md` 和 `tools/inst_sheet.py`，它们是按贝斯、吉他这类起音清楚的乐器写的：只有一遍转录支持的音被当作可疑（弦乐在混音和伴奏两遍里常被钢琴盖住，只剩分轨这一遍）；能量检查只看起音后 250 毫秒，弓弦乐起音慢；和主唱同音被当成人声串音，而弦乐常跟着旋律拉；重复段统一抹掉了各遍的变化。在修好之前，弦乐、铺底这类长音乐器可以直接用机器结果（不跑 inst_transcribe，或把 `notes/<声部>_llm/` 挪开）。后来复查同一路机器结果时发现它的音几乎都有依据，要修的是起音时间（见第 5 步的起音校正）而不是删音，所以将来改判定原则时，对长音乐器应当保留音、校正时间。

## `work/<name>/` 里的文件

```
mix.wav                         预处理后的音频
sep/                            vocals instrumental lead backing，以及 sw/ 下的 6 轨
beat/beats.tsv  struct/mix.json  chord/lv.json
lyrics.lrc | lyrics.txt         下载的歌词（有版权，只放在 work/ 下）
meta.json                       歌名、歌手（谱子标题用）
ear_checks.md                   人耳确认过的例子（这首歌的标准答案；「## 配器」一节纠正配器清单）
inventory.json  inventory.txt   配器清单（大模型判定）和它的中文摘要（inv_check --txt 生成）
inventory/                      tags.npz measure.json（测量）、draft.json review_*.json prev.json（workflow 中间结果）、
                                listen.mp3 listen.txt residual_<分轨>.mp3（试听）
notes/lead_game.mid .csv        主唱：GAME 音符
notes/lead_f0.npy               主唱：音高曲线
notes/backing_game.mid .csv     伴唱：GAME 音符
notes/backing_f0.npy            伴唱：音高曲线
notes/lyrics_align.json         歌词音拍的时间
notes/vocal_llm.json            主唱：大模型判定结果  ← 进谱
notes/backing_llm.json          伴唱：大模型判定结果  ← 进谱
notes/*_muscriptor.mid  piano_transkun.mid   乐器转录（机器）；probe_piano_muscriptor.mid 只给配器清单用，不进谱
notes/<声部>_llm/*.json          乐器：大模型判定结果，每段一个文件  ← 进谱
part_fix/<声部>/              乐器声部复查的修改和待人耳确认的疑点（part_review.js）
inst_ab/                        乐器的对比试听文件（左声道分轨，右声道谱）
score/                          grid.json score.json score.mid score.txt score.pdf score.mp3 compare.mp3
vocal_ab/                       各版本的对比试听文件
piano/                          钢琴改编（见 PIANO.md）：sections/*.ly piano.pdf piano_sync.mp3 compare.mp3
duo/                            小提琴与钢琴改编（见 DUO.md）：sections/*.ly duo.pdf violin.pdf duo_sync.mp3 compare.mp3
logs/                           各步骤日志
```
