# 三个配器清单方案的评审和推荐方案

我没有改任何文件。核实了两件事：

- `tools/muscriptor_lowmem.py` 最后一行是 `app()`，参数原样交给 muscriptor 的命令行，而命令行认 `--instruments`（main.py:217、358-365）。所以按乐器限制转写，这个脚本不用改。
- 已经扒好的歌，`notes/` 下已经有 `other_L_llm`、`other_R_llm`、`guitar_L_llm`、`guitar_R_llm`、`bass_llm`。声部一改名，这些大模型结果就对不上。所以新的声部名必须能回到旧目录名（aliases），不能省。

## 关于"第一步"

这一步做不到真正排在最前面。要测量有哪些乐器，先得有 6 轨分离、小节线和段落，这三样只是测量，不做判断。所以清单放在 prep / sep_vocal / sep_lead / sep_sw / beat / struct 之后、任何转写和定声部之前。它是流水线里第一个"决定"，后面所有声部都从它来。三个方案都是这么放的，没有分歧。

## 一、评分

### 方案 1「第 0.5 步配器清单，程序测量，Claude 命名合并」：8 分

**好的地方**
- 测量和判断分开，和现有的 vocal / inst workflow 一个思路。
- 乐器名只能从一份通用词表里选，词表外的写 `unlisted`，还要给最接近的词表项。
- id 确定性生成，`aliases` 能回到旧的 `_llm` 目录，孤立目录会报警，正好对上现有的 `guitar_llm` / `guitar_L_llm` 问题。
- 同时打印波形相关 `lr_wave` 和色度相关 `lr_chroma`：前者低、后者高，就是一件宽立体声乐器。这个判据简单，能用。
- 跨分轨的色度相关表（cross）能发现"同一件风琴分在 piano 和 other 两条分轨"。
- `inventory_check` 的覆盖校验能保证"响的来源都有归属"。
- workflow 是草稿 → 分段复核 → 合并 → 校验，token 估计 15-25 万，不贵。
- 没有清单时退回现在的行为，坏不了现有流程。

**问题**
- L/R/M/S 四个视图，再加 6 条分轨，约 32 个来源，测量和打印都偏多。
- `inv_split` 把左右拆分扩到 6 条分轨，`multi_track` 又让每个来源多跑一遍受限转写，MuScriptor 次数可能翻倍。8 GB 卡上只能串行，会变慢。
- 改动面大（下游约 300 行），没有给出分期，一上来就动下游。
- 人耳纠正的方式不够具体：只说"可以手改 json"。

### 方案 2「第 1.5 步配器分析，按源逐个判定，写 instrumentation.json」：7.5 分

**好的地方**
- 明确建议"先只做测量、证据表、workflow 和清单，不改下游，先听两首歌"，最符合"边听边改"。
- 人耳纠正做得最好：`ear_checks.md` 里「## 配器」一节的一行语法（`+ flute: other_R 25-32` / `- synth_lead` / `= organ: other_L+other_R stereo_one`）。
- `heard:true` 锁住人已确认的条目。
- `evidence` 存测量文件的 sha，测量过期会报警。
- 每个 MIDI 旁边写 sidecar，记下用的乐器列表和清单 sha，能解决"旧的 _L/_R 文件留在目录里，照样被当成已拆分"。
- 能量改看段落里最响的 10% 帧，只在前奏出现的乐器不会被整首平均淹没。
- 混音那一次保持不限制乐器，用来查清单漏掉的乐器。
- `split` 分四类（stereo_one / two / one / mixed），概念清楚。
- 一张 `instruments.py` 表统一替换掉复制在各处的 `family()`、`RANGE` / `MAXN`、`LIB`。

**问题**
- 每个源一个 agent，token 估计 40-60 万，是方案 1 的两倍多，多出来的主要是重复阅读。
- 音色统计列很多：HPSS、质心、音头、衰减、颤音率。Claude 读这些数能分清弦乐和合成弦乐，没有依据，只会让表变长。
- 把 multi 挪到 inv_measure 之前，会改动现有步骤的顺序。

### 方案 3「先定清单再补分离，每件乐器单独一条音频」：5.5 分

**好的地方**
- 方向最彻底：每件乐器有自己的音频。
- 几个小点子值得拿来用：
  - 按段落切音频、前后多留 1 小节加淡入淡出；
  - `residual_<stem>.mp3`：分轨减去所有音轨后的剩余。能听到清楚的乐器，就说明清单漏了，这是最直接的听查漏方法；
  - 同一件乐器分在两条分轨时，每小节只取能量大的那条，不相加，避开相位问题；
  - `inst_transcribe` 发现"这个声部像两件乐器"时，写回清单（`inventory_issue`）；
  - L/R 两边用 PE 嵌入的余弦相似度判断是不是同一件乐器。

**问题**
- 核心依赖 SAM Audio：权重要申请，许可是 SAM License，不是 OSI 许可；8 GB 卡能不能跑整首没测过；它是生成式模型，可能凭空做出一个目标。三条都踩在用户的规则上。
- 用 sep_refine / tracks 取代 multi_stems / multi_lr，等于拆掉现在能用的转写路径，坏现有结果的风险最大。
- 工作量最大（4-6 人日，还要多建两个 venv），第一次能听到结果的时间最晚。
- 查询分离的音频发闷、有伪影，在上面转写可能比直接在分轨上限制乐器转写还差。方案自己也承认这一点。

### 结论

以方案 1 为底。嫁接方案 2 的人耳纠正、heard 锁、sha 过期检查、MIDI sidecar、"先不改下游"的分期、按段落最响帧判断有无。再嫁接方案 3 的 residual 试听、按段落切音频、每小节取一个来源、`inventory_issue` 回写。查询分离（SAM Audio / AudioSep）推到最后一期，作为可选项。

## 二、推荐方案

### 2.1 文件格式

#### (a) 通用词表 `pipeline/inventory_vocab.json`

不针对任何一首歌，约 60 条，Python 和 js 都读它。词表的读取函数放在 `pipeline/instruments.py`。每条乐器有这些字段：

| 字段 | 内容 |
|---|---|
| family | vocal / winds / brass / keys / organ / synth / guitar / plucked / strings / bass / perc / drums |
| role_hint | 常见角色 |
| gm | GM 音色号 |
| muscriptor | 允许的 MuScriptor 乐器组，必须在 mt3.py 的 34 组里 |
| panns | 对应的 AudioSet 类名 |
| pea | PE-A-Frame 提示词 2-3 条 |
| render | 音源库键 |
| clef | 谱号 |
| range | 音域 |
| max_poly | 同时最多几个音 |
| confusable | 近邻组，例如 string_section、synth_strings、synth_pad 同组 |
| approx | 没有对应 MuScriptor 组时为 true |
| engrave | 谱面名和缩写，例如 ["Organ","Org."] |

示例两条：

```
"organ": {"family":"organ","gm":17,"muscriptor":["organ"],"panns":["Organ","Electronic organ","Hammond organ"],
          "pea":["electric organ","rock organ"],"render":"organ","clef":"treble","range":[36,96],"max_poly":6,
          "confusable":"sustain_keys","engrave":["Organ","Org."]}
"shamisen": {"family":"plucked","gm":106,"muscriptor":["acoustic_guitar","orchestral_harp"],"approx":true,
             "panns":[],"pea":["shamisen","japanese three-string lute"],"render":"guitar","clef":"treble",
             "range":[48,88],"max_poly":2,"engrave":["Shamisen","Sham."]}
```

#### (b) 测量产物 `work/<N>/inventory/measure.json` 和 `sheet.txt`

程序写，Claude 只读。

来源只用这几个：
- mix、instrumental；
- 6 条 SW 分轨；
- 有声的立体声分轨的 L 和 R。

不做 M/S 视图，免得表太长。`side_db` 作为一列数保留。

每个来源、每小节测这些量：
- `db`：相对混音；
- `peak_db`：段内最响 10% 帧；
- `active`；
- `lr_wave`、`lr_chroma`、`pan_db`、`side_db`；
- PANNs 乐器子集前 5；
- PE-A z 分数前 5。z 对每个提示词单独计算，跨全部来源和全部小节标准化。这一列先显示"未用"，PE-A 装好后再填；
- MuScriptor 原始标签分布，不经过 `family()` 归类；
- 音域和复音度。

每段落给一份汇总。`cross` 表列出各来源两两之间的色度相关和起音相关，只打印 r>0.7、两边都比 -40 dB 响的配对。

`sheet.txt` 按段落打印，格式照方案 1 的示例：

```
[chorus 1  b25-32]
 src       dB  pk  act  lrW  lrC  pan  PANNs               PE-A(z)          MuScriptor
 other.L  -14 -9  .97  .31  .88  +4   Organ .41 Synth .22  organ 2.9        organ 81% synth_lead 9%
 ...
 cross: other.L~other.R chroma .88  other.L~piano .86
```

#### (c) 判断结果 `work/<N>/inventory.json`

Claude 写，人可以改，是唯一的状态文件。

```
{"version":1,
 "measure_sha":"<measure.json 的 sha1>",
 "count":6, "vocals":["vocal","backing vocal"],
 "tracks":[
  {"id":"organ","vocab":"organ","name":"风琴","role":"chords",
   "stereo":"wide",
   "sources":[{"src":"other","ch":"LR","bars":[[9,120]]},
              {"src":"piano","ch":"LR","bars":[[25,40]],"share":"also"}],
   "bars":[[9,120]],
   "muscriptor":["organ","synth_lead","synth_strings"],
   "model":"muscriptor",
   "aliases":["other_L","other_R","other_organ_L"],
   "confidence":"high",
   "why":"chorus1 PANNs Organ .41/.37; L~R chroma .88 波形 .31 = 同一组音",
   "heard":false},
  {"id":"guitar_L","vocab":"electric_guitar_distorted","name":"失真吉他(左)","role":"rhythm",
   "stereo":"left","pair":"guitar_R",
   "sources":[{"src":"guitar","ch":"L","bars":[[17,120]]}],
   "bars":[[17,120]],"muscriptor":["distorted_electric_guitar","clean_electric_guitar"],
   "model":"muscriptor","aliases":["guitar_L"],"confidence":"high","heard":false},
  {"id":"flute","vocab":"flute","name":"长笛","role":"solo",
   "sources":[{"src":"other","ch":"R","bars":[[41,48]]}],
   "bars":[[41,48]],"muscriptor":["flutes","synth_lead"],"model":"muscriptor",
   "confidence":"low","listen":"b41-48 other 右声道：长笛还是合成主音？"}],
 "sources":{"guitar":{"split_by_bars":{"one":[[1,16]],"two":[[17,120]]}},
            "other":{"split_by_bars":{"stereo_one":[[1,120]]}}},
 "residue":[{"src":"piano","bars":[[9,24]],"what":"人声串音"}],
 "absent":[{"vocab":"acoustic_piano","why":"piano 分轨各段 peak_db < -40，PANNs 不认钢琴"}],
 "uncertain":["b41-48 长笛 / 合成主音"]}
```

规则：
- `model` 取 muscriptor、transkun（只用于原声钢琴且来源是 piano 分轨的音轨）或 none。
- `ch` 取 LR、L、R。
- `split_by_bars` 按小节写，可以在同一首歌里变化：前半首一把吉他，后半首两把。
- id 由词表名生成：同一种乐器有多件时加 `_L` / `_R` 或 `_2`。重跑时已有的 id 不能改名，只能在 aliases 里追加。

#### (d) 人耳纠正

写在 `work/<N>/ear_checks.md` 的「## 配器」一节，每行一条，`inv_check` 能解析，用方案 2 的语法：

```
+ flute: other R 41-48
- synth_lead
= organ: other L+R stereo_one
guitar 1-16: one
```

这一节的内容和 `heard:true` 的条目都是标准答案，workflow 不能改。

#### (e) 给人看的 `work/<N>/inventory.txt`

- 第一行：本曲 N 件乐器加人声。
- 每件乐器一行：名字、在哪条分轨哪个声道、哪些小节、把握。
- 最后列出待听的问题和对应的试听文件。

这就是用户问的"有几条音轨、分别是什么"。

### 2.2 怎么生成

1. 前置步骤不变：prep、sep_vocal、sep_lead、sep_sw、beat、struct、multi（混音）、multi_inst。multi_stems 照旧跑，只多加一条 piano 分轨，用来当标签探针。
2. 测量：`tools/inv_measure.py`。
   - 信号部分在 `.venv-mir` 里跑，只用 numpy 和 librosa，只用 CPU。小节线用 `score.build_grid`，段落读 `struct/mix.json`。
   - 第一版需要的 L/R 音频直接从立体声分轨里取，不依赖 multi_lr 有没有跑过。
   - PANNs Cnn14_DecisionLevelMax 和 PE-A-Frame base 放在新建的 `.venv-tag` 里，用 cu124 的 torch，写 `inventory/tags.npz`。
   - PANNs 在 CPU 上就够快。PE-A base 用 fp16，估计 2-3 GB 显存，8 GB 卡串行跑没问题。这两个数都要实测。
3. 打印：`tools/inv_sheet.py`。
   - 默认按段落打印总表。
   - `--src X --bars a b` 打印逐小节明细。
   - `--cross` 打印跨来源相关表。
   - 阈值只决定打印什么，不决定"有没有这件乐器"。
4. 判断：`pipeline/llm/inventory.js`，判断原则写在 `pipeline/llm/inventory_guide.md`。
   - draft：一个 agent 读 guide、词表、「## 配器」一节和总表，写草稿。
   - review：每 2-3 个段落一个 agent，核对乐器进出的小节、有没有漏掉、有没有把串音当成乐器。
   - merge：一个 agent 汇总复核意见，统一 id 和 aliases，写 `inventory.json` 和 `inventory.txt`。
   - check：跑 `tools/inv_check.py`，不通过就打回 merge，最多 2 轮。
   - guide 里的通用规则：
     - 一件乐器至少要有两类独立证据：标签类（PANNs 或 PE-A）一类，转写或信号类（MuScriptor 分布、能量、音域）一类；
     - 波形相关低、色度相关高，记为一件宽立体声乐器；两个都低，才是两件；
     - 跨分轨色度相关高，合并成一件乐器；
     - 近邻乐器之间二选一时，confidence 写 medium，并写 listen 问题；
     - 只有 PE-A 一列支持的民族乐器写 low，加 listen 问题；
     - 认不出的写进 uncertain，不要编。
5. 校验：`tools/inv_check.py` 检查这些：
   - 格式；
   - 覆盖：每个来源只要有一段 peak_db > -40 且 active > .5，就必须归到某件乐器或 residue；
   - 乐器活跃的小节里，它的来源不能低于 -50 dB；
   - muscriptor 组都在 mt3 词表里；
   - pair 双向；
   - 同一来源同一小节里有两件乐器时，why 必须写出区分它们的证据；
   - 「## 配器」一节全部满足，`heard` 条目没被改动；
   - `measure_sha` 和当前测量一致。

   最后打印一行 SUMMARY。
6. 试听：`tools/inv_listen.py` 生成 `inventory/listen.mp3` 和目录文件 `listen.txt`，片段之间用提示音隔开。
   - 每件乐器两段：一段最响，一段刚进入的位置（进入前 2 秒加进入后 6 秒）。
   - 一段取自清单说它不演奏的小节，应该听不到它。
   - 每个写了 stereo 或 split 的来源，同一小节按 L、R、L+R 各放 4 秒。
   - 每条分轨一个 residual：按清单切掉已认领的段落和声道后剩下的部分。能听到清楚的乐器，就说明清单漏了。
   - listen 问题全部列在最前面。

### 2.3 下游改动（按实现顺序，每期都能单独听）

#### 第 1 期：只出清单，下游不动

1. 新建 `pipeline/inventory_vocab.json`、`pipeline/instruments.py`（读词表的函数，约 50 行）。
2. 新建 `tools/inv_measure.py`、`tools/inv_sheet.py`、`tools/inv_check.py`、`tools/inv_listen.py`。
3. 新建 `pipeline/llm/inventory.js`、`pipeline/llm/inventory_guide.md`。
4. `pipeline/run.py`：
   - STEPS 在 multi_inst 之后加 inv_measure；
   - multi_stems 的分轨名单加上 piano；
   - 新增参数 `--until inv`，跑到这里就停。

   其余不动。
5. `pipeline/score.py`：只加只读的展示，build_parts 一行不改。
   - score.txt 开头打印清单；
   - 每小节给声部加标记：`!` 表示清单说不在、却有音（疑似串音），`~` 表示清单说在、却没有音（疑似漏音）；
   - score.json 加一个 inventory 字段，原样复制清单。

   没有清单时什么都不加。
6. `docs/TRANSCRIPTION.md` 加"第 1.5 步"。`docs/MODELS.md` 登记：
   - PANNs：代码 MIT，Zenodo 上的权重许可要先核实；
   - PE-A-Frame：Apache-2.0；
   - 说明为什么不用 Essentia / MAEST：CC BY-NC-SA。

#### 第 2 期：声部改为从清单来（这时转写本身还不变）

7. `pipeline/score.py` build_parts：有清单时走新路径。
   - 先放 vocal 和 backing vocal，逻辑不变。
   - 每件乐器生成一个声部，声部名就是 id。
   - 音来自它所有来源上已有的运行：`stem_<s>` 或 `stem_<s>_<L|R>`，加上 mix 和 inst 两次运行里标签属于 `track.muscriptor` 的音，只留 `bars` 范围内的，前后各多留 1 小节。
   - `split_by_bars` 为 stereo_one 的小节，L、R 两次运行合并成一个声部。
   - 能量过滤 `Stem.supported` 用这件乐器自己的来源。有多个来源时，每小节只用能量大的那个，不相加。
   - 同一个音被两件乐器都认领时，分给在该音高上支撑更强的一方。
   - `inst_llm`：先读 `notes/<id>_llm`，读不到再按 aliases 读，并打印"用了旧名目录"。没有任何声部读到的 `_llm` 目录打印 WARNING。
   - `write_midi` 的音色用 `vocab.gm`。
   - `pc_hist` 给 role=bass 的声部权重加倍，family=drums 的不计入。
   - 旧的 `family()`、357 行"按名字选分轨"、380-408 行左右拆分改写，只留在没有清单时的退回路径里。
8. `tools/inst_sheet.py`：
   - `family`、`base`、`stem_name`、`wants`、`NAMED` 改成查清单；
   - M 和 I 列只收 `track.muscriptor` 里的标签，这样 other 类声部的"三次结果互相印证"也能起作用；
   - piano 声部增加 Transkun 的 T 列；
   - 新增一列"清单：在 / 不在"；
   - 表头列出同一来源上还有哪些乐器；
   - 另一声道的文件从 `pair` 的来源取，不再拼名字。
9. `tools/inst_check.py`：
   - RANGE、MAXN 和贝斯双音规则（327、361、363）改从词表读：range、max_poly、family=bass；
   - 路径改用 id 和清单里的来源。
10. `pipeline/llm/inst_transcribe.js` 和 `inst_guide.md`：
    - parts 可以不填，默认取清单里 model 不是 none 的全部 id；
    - 传了 parts 时必须是清单里的 id，否则报错，不能静默跳过；
    - 每个 agent 的提示里加上这件乐器的清单条目；
    - 清单说它不演奏的段落不派 agent；
    - 输出可以带 `inventory_issue`，写进 `notes/<id>_llm/issues.json`，交给 inventory.js 的 merge 处理；
    - inst_guide.md 里讲固定 6 轨和 `_L` / `_R` 的段落（5-6、52-60）改成讲来源和清单。

#### 第 3 期：转写也按清单来

11. `pipeline/run.py`：
    - 新步骤 multi_track：每个来源跑一次 `muscriptor_lowmem.py transcribe <src.wav> --instruments <该来源上所有乐器组的并集>`，输出 `notes/track_<src>_<ch>_muscriptor.mid`，旁边写 sidecar `.json`，记下乐器列表和清单 sha；
    - 混音那一次保持不限制乐器，用来查清单漏掉的乐器；
    - L/R 拆分改由 `split_by_bars` 决定，`lr_corr` 只作为证据列；
    - Transkun 只在清单有 model=transkun 的乐器时运行；
    - PIANO_MIN_DB 改为任一段的 peak_db；
    - sidecar 的 sha 和当前清单不一致时重跑。
12. `pipeline/score.py`：受限转写的结果作为 S 列优先使用；旧的 stem 运行保留，作为对照列。
13. `tools/inv_check.py` 加一项转写后的检查：不限制乐器的混音那次，某个标签在某段占比 > 15%，而清单里没有对应乐器，就报"疑似漏掉乐器"。

#### 第 4 期：渲染、谱面、改编

14. `pipeline/render.py`：LIB 按 `vocab.render` 选；对应的音源库没有时退回 GM soundfont，并打印用了哪个音源；backing vocal 不再被渲染成钢琴。
15. `pipeline/engrave.py`：
    - 乐器名和缩写用 `vocab.engrave`；
    - 谱号用 clef；
    - 谱表顺序按 family；
    - family=drums 的用鼓谱表；
    - 歌词仍然只挂在 vocal 和 backing vocal 上。
16. `pipeline/llm/piano_guide.md`（18-25、75-77、86-88）和 `duo_guide.md`（42-62）：
    - 改编前先读 inventory.txt；
    - "每小节谁在演奏"以 score.txt 的清单标记为准，带 `!` 的小节不算乐器进入；
    - 织体按 role 和 family 对应：pad 对应长音加踏板，rhythm 对应分解和弦，solo 对应旋律式的右手；
    - duo_guide.md:62 的 `sep/sw/guitar_*.wav` 改成清单里的来源；
    - `piano_arrange.js:32`、`duo_arrange.js:33` 的 schema 示例改用清单 id。
17. `tools/piano_check.py`：
    - "这一小节有没有贝斯"改看 role=bass 且本小节活跃的乐器，合成贝斯也算；
    - 乐队密度按乐器数算，wide 乐器算一件。

    `tools/vocal_listen.py:33` 的对比来源改用清单里的来源。

#### 第 5 期（可选）：查询分离

18. 只对"同一来源、同一小节、声像也重叠"的乐器，试 AudioSep（MIT）或 SAM Audio base（权重要申请，许可不是 OSI，要标出来）。
    - 分离结果只用作转写的输入，不用作"这件乐器存在"的证据。
    - 分离后重新测量：目标乐器的分数没有升、其他乐器的分数没有降，就退回不分离。

### 2.4 保持不变

- 6 轨分离、人声和伴奏分离、主唱和伴唱分离、beat、SongFormer 段落。
- 整条人声线：GAME、vocal_llm、backing。
- 原声钢琴继续用 Transkun。
- `pipeline/piano_build.py`、`tools/duo_check.py`、`tools/duo_bowing.py`。
- 已有的 `notes/*_llm` 结果，靠 aliases 继续读到。
- 没有 inventory.json 时，所有步骤照旧运行，只打印 WARNING。
- 第 1、2 期不改 multi_stems / multi_lr，也不改已有的 MIDI 文件。

### 2.5 需要用户决定的问题

1. PANNs 权重放在 Zenodo，许可要先核实，我记得是 CC BY 4.0。PE-A-Frame 的依赖（perception_models）可能要求更新的 torch，和 cu124 冲突。装不上时，退回 LAION-CLAP（CC0 / Apache）滑窗，代价是没有帧级时间。这个退路接不接受？
2. 流水线要在清单这里停下，等 Claude 跑完 inventory.js 再继续，跑新歌要多一步命令。接受这种两段式吗？还是希望 run.py 自动接着跑，清单没有人听过也照样往下走？
3. 清单出来后，是否要求先听一遍 listen.mp3 再往下跑？听过的条目写 `heard`，之后就不再改。
4. 声部名用英文 id 加中文 name，谱面上用英文 engrave 名（Organ / Org.）。这样可以吗？谱面要不要用中文？
5. 已经扒好的歌里已有的 `other_L_llm` 等大模型结果，按 aliases 并进新声部就算了，还是在新声部上重跑 inst_transcribe？如果 other_L 和 other_R 被判成同一件风琴，两个旧目录的音要合并，可能有重复的音。
6. 第 5 期的查询分离要不要做？要做的话，SAM Audio 的许可和申请权重能不能接受，还是只用 AudioSep？
7. 第 4 期渲染：风琴、合成器、弦乐用 GM soundfont 渲染，可以接受吗？需要的话，要不要另外找开源音源库？
8. 判断粒度：在段落表的基础上，Claude 可以按需要看逐小节明细，这样够用吗？还是要求每件乐器的进出都精确到小节（token 会多）？

### 2.6 最小第一版（先在一首测试歌上，靠听来验证）

**范围**
- 只做第 1 期，其中 PE-A 先不装，那一列显示"未用"。
- 测量用信号统计、PANNs（CPU）、已有的 MuScriptor 标签。新增的 piano 分轨探针要用 GPU 跑一次 MuScriptor。
- 不改 build_parts，不碰已有的 MIDI 和 `_llm` 结果。

**要做的东西**
- `inventory_vocab.json`，先写约 30 条；
- `inv_measure.py`，只测 db / peak_db / active / lr_wave / lr_chroma / pan，以及 PANNs 前 5、MuScriptor 分布、cross 表；
- `inv_sheet.py`；
- `inventory.js`，只有 draft 和 merge 两个 agent；
- `inv_check.py`，只做格式和覆盖两项检查；
- `inv_listen.py`；
- score.txt 开头打印清单，加 `!` / `~` 标记。

估计 1.5-2 天。

**听什么**（只用来验证，代码里不写任何一首歌的规则）
1. inventory.txt 第一行的乐器件数，和自己听原曲数出来的是否一致。
2. listen.mp3 里每件乐器的片段，是不是写的那件乐器；"不演奏"的片段里是不是真的听不到它。
3. 左右声道都有的一件宽声场乐器（例如风琴或合成铺底）应该是一件乐器，判为 stereo_one，可能还带一部分别的分轨，不能被拆成两件，也不能只剩几个音的残片。
4. 这时 score.txt 里它的 other_L、other_R 应该被标成"清单里是同一件乐器"。
5. residual 里不应该还有清楚的乐器。

**之后**
- 听出来的错误，写进 `ear_checks.md` 的「## 配器」一节，只重跑 merge 和 check。
- 属于普遍现象的，提炼进 `inventory_guide.md`。
- 清单在这首歌上听着对了，再用一首有单吉他段落的歌检查"只有一把吉他的小节判为 one"。
- 两首都对了，再装 PE-A，并开始第 2 期。

## 三、用户的决定（2026-11-29）

- 清单出来后流程不停，不等人听过再往下跑（没有 heard 闸门；`heard` / 「## 配器」仍然可以用来纠正，只是不阻塞）。
- 谱面乐器名用英文（`engrave` 字段，如 Organ / Org.）。
- 已经扒好的歌先不按新流程重跑；第 1 期不改 build_parts，不碰已有的 MIDI 和 `_llm` 结果。
- PE-A-Frame 可以装：`perception_models`（git HEAD）+ torch 2.6.0+cu124 + torchaudio 2.6.0 + torchdata 0.11.0 + torchcodec 0.2.1+cu124 + timm 1.0.15 + decord 0.6.0，依赖解析通过（python 3.11）。运行时是否可用仍需实测；跑不通时这一列显示"未用"，不阻塞第 1 期。
