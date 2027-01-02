# 制作与续做手册

供本项目中的 Codex 主对话与子智能体执行。用户用自然语言委托。脚本完成确定性的本机工作，Codex 核读证据并分派译校。按任务实际情况继续到交付，不为样片和孤立语言疑点额外停工。

## 1　准备与登记

面向 Apple Silicon Mac。确认有 uv、ffmpeg、ffprobe、swiftc 和 Vision。下载工具按需使用 Node。系统 FFmpeg 负责探测、取帧、封装与解码，压制由 imageio-ffmpeg 包含 libass 的版本完成。使用 Python 3.12，保留断言。仅查进度时可用系统 Python 直接运行 film.py，不安装依赖。

将 `skill` 替换为当前已加载的 SKILL.md 所在绝对目录。工作区优先用用户指定位置或已登记影片所在的根目录。全新项目可在用户工作目录下建 `film-subtitles`。切换终端、调用子智能体或恢复会话时重设变量。

```sh
skill="$HOME/.agents/skills/codex-video-subtitle-skill"
export FILM_SUBTITLES_HOME="$PWD/film-subtitles"
mkdir -p "$FILM_SUBTITLES_HOME"
cd "$FILM_SUBTITLES_HOME"
py="$PWD/.venv/bin/python"
df -h .
```

模型、字体与影片都写到工作区。未设环境变量时，程序取调用时的当前目录。不要在技能目录内制作影片。仅为制作任务新建专用环境，复用时先核对依赖，避免清理其他项目的虚拟环境。安装后再次运行字体和模型脚本会检查缓存。

```sh
uv venv --python 3.12 .venv
uv pip sync --python "$py" "$skill/requirements.lock"
"$py" "$skill/scripts/fonts.py"
"$py" "$skill/scripts/models.py"
```

- [字体准备](../scripts/fonts.py)按固定版本下载思源黑体和宋体的 Noto CJK 简中单字体及 Golos Text，校验 SHA-256。离线时用 `--from-dir` 指向包含三个源字体的目录，文件名和摘要见 SOURCES。字体子集随输出附原版权和许可。原文字体默认覆盖拉丁和西里尔字母。更换时传 `FILM_ORIGINAL_FONT` 和 `FILM_ORIGINAL_FONT_LICENSE` 两个文件的绝对路径，另两种字体对应 `FILM_FONT`、`FILM_SCREEN_FONT` 和各自的 `_LICENSE`。先确认允许修改、嵌入及重新分发。复杂塑形文字需要另行适配和实测。
- `models.py` 按修订号、文件长度和大文件摘要核实两套 MLX 权重。预留原片、两版输出、OCR 帧、复核音画、音频和旧版本空间。字库和模型只需下载一次，通常可在同一工作区跨片复用。
- 简单查进度用 `python3 "$skill/scripts/film.py" status "$id"`。续做用 `"$py" "$skill/scripts/flow.py" next "$id"`，它会检查前置任务，并可刷新工作合稿。锁仍在时检查现有进程和日志。显示 stale 说明锁已释放，检查未完成步骤再续做。

核实片名、制片年份、语言和版本。先读已有 `films/*/manifest.json`，同名通过目录名消歧。新片可按下例登记，以下为虚构片名和示例路径。用 `ffprobe -v error -show_streams -show_format -of json` 核对实流。多个视频或声音流以 `--vi`、`--ai` 指定绝对流号，检查封面、配音和评论轨。

```sh
"$py" "$skill/scripts/film.py" init station-2026 --title 车站 --alias Станция \
    --alias Stantsiya --alias 'The Station' --lang ru \
    --video "$HOME/Movies/picture.webm" \
    --audio "$HOME/Movies/sound.m4a"
```

- 含声视频只传 `--video`。不同剪辑用已有主目录名并传 `--edition restored`，之后每条 `film.py` 或 `flow.py` 命令带同一选项。底层脚本的影片路径也要指向该版。
- 获准的公开链接用 `--url "$url"` 替代本地文件参数，禁用播放列表，按可用分辨率、帧速和质量选取，优先原语声轨。检查 `work/download/*/formats.json`、`selection.txt`、实际流与语种样段。缺段重试后中止，不能静默拼接残片。清晰度取决于站点当时可见的流。不要绕过登录、加密或地区限制。没有语言标签时必须用内容判断。
- 文件复制到 `source` 并设为只读。清单记录流、SHA-256 和原始时间轴。遇到明显时差、片头剪辑差异或非零起点，先检查版本与头中尾同步线索。在有证据时另存校正版本及映射。禁止直接截短原件、覆盖清单或为凑齐时长自动变速。

音频已经备好、画面仍在下载时，可先用 `"$py" "$skill/scripts/early_audio.py" films/station-2026 "$HOME/Movies/sound.m4a" --lang ru --engine p` 预识别单轨音频。只在能确定对应剪辑和语言时使用。画面备齐后仍按上例用同一目录、同一音频登记影片，再执行 recognize 补齐其余步骤。若音轨、版本或时钟不符，单独登记正确材料。

### 同一影片分上下部

以《归途》为例，影片目录 `films/journey-home-2026`。共同资料放在此处的 `research` 目录，分部交付时把本版用到的考证、术语表各自存入分部的 `research`。登记时使用相同目录名和片名别名，按原顺序分别设 `--part 1 --title 归途·上部` 和 `--part 2 --title 归途·下部`。后续 `status`、`next`、`recognize`、`recheck`、`stage`、`publish`、`verify`、`copy` 都传相应的 `--part N`。`--edition` 可在指定部内另立剪辑。

```sh
"$py" "$skill/scripts/flow.py" next 归途 --part 1
"$py" "$skill/scripts/flow.py" next 归途 --part 2
f=films/journey-home-2026/parts/part-2
```

先在片厂页面核准集次和版本。遇到登录验证时，按用户对片源的授权选择官方同版。核对取得的视频尺寸、时长和声音。标注 4K 修复的影片在不同平台可能提供不同的最高分辨率。保留公开入口和不含临时地址的流信息，绝不保存登录资料。沿用原片尺寸。

## 2　本机识别和并行资料核查

以下用虚构的单部影片示意。已做完的片不必重跑。时间以毫秒计，区间含起点、不含终点。换片修改名称、语言、片头尾时间。可单独调用各小脚本恢复。

```sh
id=station-2026
f="films/$id"
"$py" "$skill/scripts/flow.py" recognize "$id" --head 205000 --tail 15000 --interval 3600 --vision ru-RU
"$py" "$skill/scripts/flow.py" next "$id"
```

- 默认并行识别并滚动比对。资源紧张时给 `recognize` 加 `--conservative`，按相同标准串行执行。识别未完成时仅处理证据已齐、能取得任务票据的批次。
- `prepare` 固定 16 kHz 单声道 PCM 仅供识别。`asr.py` 先做语音活动检测，保留头中尾样段、带上下文的主切和 47.5 秒复切。`p` 为 Parakeet，`w` 为 Whisper。实际引擎见 `work/asr/profile.json`。`cues.py` 切句分批，`compare.py` 输出逐词归属、差异、孤立词组与未覆盖声音。`focus.py "$f" 2527000-2539000 --engines pw` 可另做增益归一的局部复识。
- `flow.py` 的 `DUAL` 是当前两模型路线。其余语言默认 Whisper 主切加复切，比较文件中的同一主稿不能充当第二模型证据。另行核实语种支持，有合适本机方案时增加独立对照，缺口写入报告。`ru` 字段在工程中始终表示原声语言正文。
- 资料子智能体独立联网核查片名版本、主创、改编、人物职务与关系、时代制度、称谓与行业词。写 `research/context.md` 和 `glossary.tsv`。列来源链接、冲突及影响的台词，片厂和原始材料优先。检索用公开线索。外部对白和剧本仅供核对，不能据此补造本片听不清的话。
- `screen.py` 依次执行 `scan`、`choose`、`extract`、`ocr`、`sheets`。选帧时可追加 `--extra` 及时间列表。画面改变、纸张、笔画密度、镜头代表帧和定时补查共同选图。确认 Vision 支持指定语言，缺少时补合适的本机 OCR 和 Codex 视觉核读并记录实际情况。多画面流先将所需画面无损另存成唯一视频流，确保视觉处理与压制相同。
- 两条路线并行，模型按顺序释放。原片音轨不上传，向 Codex 提供必要的文字、时间、局部图版和证据。每片各自维护术语和人名。不要把上部电影的具体样段时间、对照结论和脚本判例复制过来。

## 3　画面核读

原字母与 OCR 结果可能属于不同文字系统。例如俄文 КАССА 可能被识别成拉丁字母 KACCA。结合语言、字形和现场语境判断。

核读 `work/screen/sheets/all*.jpg` 与镜头图版，按 `frames.jsonl`、`vision.jsonl` 对照。对手写、日期、数字、模糊字、残缺标语和纸面特写回取清晰原帧及相邻帧。重复画面可引用同一条，消失再出现按区间另列。抽查早中晚和弱识别区间，覆盖明暗、运动、静止、短镜头。发现漏判后加密同类场景再抽查。图形检测及时间相交均不能替代读图。

画面子智能体写好以下文件并在 `research/screen.md` 标明覆盖量、未读出内容、复查范围和成本。JSONL 每行一个对象，路径相对影片目录。确无画面文字时事件文件为空，样本仍逐一记去向。

| 文件 | 约定 |
|---|---|
| `work/screen/events.jsonl` | 按时间排序。`id` 为 V 加四位数字，`start,end,ru,zh,pos,doubt,evidence`。位置 top、mid、bottom 分别以字块的上沿、中心、下沿为锚点。evidence 为指向原帧的单个相对路径，doubt 无疑时为空字符串。 |
| `work/screen/decisions.jsonl` | 按样本顺序保留 frames.jsonl 的 `frame,ms,file` 和 vision.jsonl 对应行的 `sha256`，另有 `hits` 数量、`events` 编号数组、`decision` 复查结论。每条 V 至少关联一个显示时段内的样本。候选不足时补取、重核，不挪动时码凑数。 |
| `research/unreadable.jsonl` | 无法辨认的线索写 `id,start,end,reason,evidence`，编号用 B。 |
| `research/placements.jsonl` | 移位时写 `id,expected,pos,pos_y,reason`，expected 为原中文，纵坐标按 1080 高。需要横向避让时在画面事件里另写 `pos_x`，单位为等比例缩放后的像素，取字块水平中心。 |

```sh
"$py" "$skill/scripts/screen.py" "$f" audit
```

若原片底部有字幕或滚动声明，`research/keep-clear.json` 可写成 `[{"start":582950,"end":613400,"pos_y":955,"reason":"底部滚动文字"}]`。上下两行对白在相交时段一起抬高，四条 ASS 轨与压制版同步修改。`research/proofs.json` 可指定 `{"player":134,"times":[134,177,594.5]}`，单位秒。应覆盖多种底色、上下文字同时出现、长行和分场。

## 4　分批翻译、独立复校

1. 按 `work/batches/NN.tsv` 分配。文件首行有批次标识和时间范围，正文为序号、持续秒数、主稿。实际起止毫秒见 `work/cues.jsonl`。提供 `work/alternate/NN.tsv` 的复切差异、`work/compare/NN.tsv` 的模型差异、邻批上下文、人物表、画面和考证。批次边缘须读完相邻场景。子智能体只写指定阶段和批号。
2. 翻译者先校定原文再译。审校者先独立判断原文难点，再逐条比对初译。检查主体、人员职务、敬称变化、金额、否定、反讽、重复、打断和跨场呼应。约定每位实际参与者一个唯一的 ASCII 标识。不得用改名模拟独立角色。
3. 每行用 `序号 中文|校定原文|疑点|理由`。首个空格分开序号，竖线分隔其余字段。空字段或 `-` 继承上游，疑点栏 `!` 表示经核实后清除。`[SKIP]` 须填疑因。初译须全批，审校真正逐条读完后可只提交改动，用 `--covered` 确认实际审过的全部编号，含未改项。不要在正文嵌 ASS 命令。把各自提交稿存到本片 `work/inbox` 等独立位置。
4. 先按[分批协作规程](efficiency.md)获取本批本阶段的任务包。`stage` 依次为 `draft`、`review` 和按需执行的 `final`。`research/require-final.json` 可指定需第三轮复核的批号数组。每轮开工前把任务包中的 `ticket` 保存到对应任务记录，不要提交时临时生成。`actor` 为真实角色的唯一代号，`input` 为该角色提交的稿件。审校改动每行都要填理由。

```sh
v=v001
batch=01
key=$(awk 'NR==1 {print $2}' "$f/work/batches/$batch.tsv")
"$py" "$skill/scripts/dispatch.py" "$f" "$v" "$stage" "$batch"
# 完成对应工作后，用开工时保存的 ticket 提交
if [ "$stage" = draft ]; then
  "$py" "$skill/scripts/submit.py" "$f" "$stage" "$batch" "$key" "$actor" --ticket "$ticket" < "$input"
else
  "$py" "$skill/scripts/submit.py" "$f" "$stage" "$batch" "$key" "$actor" --ticket "$ticket" --covered "$covered" < "$input"
fi
```

主对话在 `research` 整理以下增量文件，均用全片时钟。变更前将旧判断另存。查完所有孤立词组和音段，逐条检查目标编号与实际时段是否相符。资料不足的保守翻译并显式留疑。

| 文件 | 内容 |
|---|---|
| `resolutions.jsonl` | `work/asr/alt-extra.jsonl` 和 `w-extra.jsonl` 中每个 X 组都写 `id,text,target,reason`，编号加 `alt-` 或 `w-`，原样保留 text。target 为 D 或 U 编号，未采用填 null。最终对白未覆盖的 `speech.jsonl` 音段同样写 A 编号、去向和理由。无项时留空文件。 |
| `additions.jsonl` | 补入对白，`id,start,end,ru,zh,doubt,evidence`。编号用 U，时间固定。 |
| `edits.jsonl` | 每个 D 限一行，含 `id,expected,reason`。expected 为上一轮原文，可追加 `ru,zh,doubt,start,end,fixed`。精确时间设 fixed 为 true。 |
| `notes.jsonl` | `id,start,end,zh,ru,source,explanation`。编号用 N，原文字段留空。必须有可信来源，短注首现，长说明入随片译注。 |

每部都要按[译注与典故导览](allusions.md)核对五类典故并编写 `research/guide.json`。暂存后核对 `典故导览.html` 和上屏短注，检查有无错引及误读。只改导览也须检查暂存版本。

## 5　样片、成片前逐项复核与交付

以下用首版举例。修订时所有命令使用同一新版本号，并在处理原疑点前先执行一次 `recheck` 留下原始记录。

```sh
"$py" "$skill/scripts/assemble.py" "$f" --preview
"$py" "$skill/scripts/audit.py" "$f" --preview
"$py" "$skill/scripts/pilot.py" "$f" 0
"$py" "$skill/scripts/assemble.py" "$f"
"$py" "$skill/scripts/audit.py" "$f"
"$py" "$skill/scripts/flow.py" recheck "$id" --version 1
```

### 由 Codex 主动分派，逐项复听、核图和裁定

执行[成片前复核规程](recheck.md)。按本次合稿中所有带疑因的对白 D、补句 U、上屏画面 V 以及 `research/unreadable.jsonl` 的 B 编号取证。未采用的语音候选和识别误报仍按第 4 节核查去向。先固定清单，再改稿。每次 `recheck` 只为新增或未完成的项目取证。零疑点也生成索引。

1. 在 `work/recheck/v001/复核索引.html` 检查原始清单。子智能体逐项听原轨的原速和慢放片段、核对口型，对照画面文字出现前后的原尺寸帧。各自写 `observations/<编号>.json`。只运行命令不会启动子智能体。
2. 主对话核实证据，按第 3、4 节修订实际稿件，写本版复核目录的 `decisions.jsonl`。有新增疑点就重跑同版 `recheck` 并补派。全部处理后核对索引，再确认本次合稿。保守读法和未辨项继续写入疑点清单，不要求用户逐条决定。
3. `stage` 与 `publish` 在编码或沿用缓存前都会核查编号、原始证据、听看记录、裁定和合稿。缺项、证据不符或定稿变化时先修复、复核差异，再次确认。暂存后检查交付版索引的成片定位和附件。

```sh
"$py" "$skill/scripts/screen.py" "$f" audit
"$py" "$skill/scripts/flow.py" recheck "$id" --version 1 --finalize
"$py" "$skill/scripts/audit.py" "$f"
"$py" "$skill/scripts/flow.py" stage "$id" --version 1
```

- 样片编号从零起，按 `work/asr/timeline.json` 的 pilot 实际窗口调整，短片可能只有 0。预览不能代替全片审核。`pilot.py` 优先读正式合稿，修订时先生成同期合稿，再复查样片。
- 检查亮景、暗景、移动、人脸、字密处、关键文书和字幕同屏。中文 9 字/秒、16 字/行，原文 17 字符/秒、42 字符/行为起始提醒。检查上下栏合计阅读量。精简译注优先，避免删去关键事实。对白两行下置，画面金色宋体，注释顶部浅绿。字库缺字时更换有嵌入许可的字体并核对授权文件。`FILM_ORIGINAL_FONT` 可切换原文单字库，其他书写系统特别是复杂塑形需另测。
- 暂存目录是 `deliveries/.building-v001`。检查报告、清单、字体、完整解码、独立字幕回读、时间戳、分段接缝和播放器显示。若已有 IINA 实例，自动测试会跳过，保留用户窗口，另用可用的解码器核对并注明范围。未逐句实际听核或未验证口型的要分别披露。
- 对于 AV1 视频，若 MKV 封装省略时间单元分隔符，分别恢复和移除分隔符，双向验证视频流摘要，同时核验显示时码。在兼容的 Mac 和 FFmpeg 上可试用 `FILM_AV1_VT=1` 启用部分 AV1 硬件解码路径。先验证样片与时间戳，失败时取消设置并重新验证。
- 符合分段条件的 25 fps 片源按 40 毫秒对齐，每 80 秒一段。明细见 `work/parts`。其他帧率按片源时基保留每帧显示时间和原始起点。Mac 可用 VideoToolbox 时采用整片硬件编码，失败回退到软件，也可用 `FILM_CPU=1` 指定软件。检查逐帧时间差及字幕出入点前后各两帧。全长解码用 `-fps_mode:v passthrough -enc_time_base:v 1:1000000`，保留相邻末帧的短间隔，并核对实际解码帧数和原片显示时间戳数量。若调试时更改了检查代码，旧任务退出后重新运行同版本 `stage`，让新进程重读校验逻辑。验收缓存绑定输入、成片、字幕、字体、检查程序和解码记录，发布时重核文件内容。变帧率、大幅非零起点、多流或新片特殊封装先试样段，适配检查后再交付。不要放宽校验来掩盖错位。

```sh
"$py" "$skill/scripts/flow.py" publish "$id" --version 1
"$py" "$skill/scripts/flow.py" verify "$id"
"$py" "$skill/scripts/flow.py" next "$id"
```

`publish` 只在本机建立新版本，不向外分发。已存在的版本号不可重写。旧版不变，`deliveries/current` 指向新交付。失败时保留暂存目录，先修复再用同一待完成编号重试。校验会重用摘要匹配的导出和完整解码记录。初次发布后修订将编号递增。只改资料时也要重新生成报告，`next` 的“无变化”只判断字幕事件、未辨线索、字体和已交付文件。

交付目录的 `复核索引.html` 与 `观影索引.html` 分开。前者可检索原疑点、查听看依据及裁定、切换原帧、听录音和回看成片，后者可浏览全片对白。疑点清单和逐项记录中的编号可直接打开对应条目。选择带时刻的原帧或补图后用“定位此帧”核对成片。一个疑点有多个镜头时，选择字幕下的回看按钮可更新定位链接。用 `复核索引.html#2-B0003/V0007` 这样的片段标识直达特定字幕，单部用 0 作为分部号。移动时保留交付目录结构。分部发布后在电影总目录自动汇总各分部当前版本，按各自时钟定位。可用 `flow.py review-index "$id" --part 1` 重建合辑，剪辑版另传 `--edition`。

### 将观看副本放入下载目录

`publish` 在本机版本发布完成后自动复制一份完整硬字幕 MP4，保留原声、中外对白、画面翻译和译注。默认目标是 `~/Downloads/中文片名（年份）.mp4`。仅在用户指定只保留项目交付时给 `publish` 加 `--no-download-copy`。`status`、`next`、`stage`、`verify` 都不会复制。

如已发布但副本丢失、用户要求补拷，或发布后只有复制失败，核实版本并单独执行下面的一条命令。不要递增版本、重发或重压。

```sh
# 当前版
"$py" "$skill/scripts/flow.py" copy "$id"
# 指定 v001
"$py" "$skill/scripts/flow.py" copy "$id" --version 1
```

`copy` 核对版本、影片清单、验收报告、全片解码记录与唯一 MP4 的 SHA-256。副本独立于项目文件。相同文件复用，同名异内容、符号链接或指向项目原件的硬链接均跳过，依次尝试 `片名（年份）-v002.mp4`、`片名（年份）-v002-2.mp4` 等。程序在下载目录下先校验临时文件，再以排他方式创建最终文件，并复查副本。默认仅复制 MP4。

检查 `progress/download-copy.json` 的本次执行状态与 `work/verify/downloads-vNNN.json` 的成功凭证。文件可能在复制后被用户移动，回复前核对实际路径。优先提供下载目录中的可播放副本，再列项目内保留的文件。

## 6　验证

从交付目录打开两个 HTML 页面，检查搜索、筛选、定位、音频试听、补图和窄屏布局。额外的自动化测试脚本位于公开仓库根目录的 tests，未随单个技能目录安装。完整解码只说明文件能读完，外文听辨、译文质量和人工取舍需分别记录。
