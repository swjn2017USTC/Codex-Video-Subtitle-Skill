# Codex Video Subtitle Skill

在 Codex 里用一句话，把外语电影或视频做成中文加原语的双语字幕版。可以交给它一个带声音的视频、分开的音画文件，或允许下载的公开链接。默认交付可以直接播放的 MP4、能切换字幕的 MKV、独立字幕、观影索引、复核索引和离线典故导览。

有些关键信息只在画面里停留几秒。比如演员念完信，翻过纸，信首才短暂露出来。这个技能会把对白和画面分开检查。遇到信件、招牌、表格、横幅和片头片尾，Codex 会沿前后镜头找更清楚的原帧，把能确认的内容译到画面空处。仍看不清的字留在疑点清单里。

识别、取帧、排版、压制和校验在本机运行。Codex 主对话负责联网查证背景、分派翻译和独立审校、核对关键证据。每次成片前，子智能体逐条复听存疑对白、查看画面疑点的前后帧。你可以在复核索引里听原声、看原图，检查一处修改的理由。

[安装说明](#安装) · [制作手册](codex-video-subtitle-skill/references/workflow.md) · [逐项复核](codex-video-subtitle-skill/references/recheck.md) · [更新日志](CHANGELOG.md)

初译按场景难度分配，审校逐条确认。资料或译稿变化后，脚本会标出需要重新核对的批次。可通过[效率报告](codex-video-subtitle-skill/references/efficiency.md)查看各步骤耗时、失败和缓存复用情况。无法确认的额度留空。

**从首版升级**　已交付版本可继续查看。下次制作时，每个分部需按[导览说明](codex-video-subtitle-skill/references/allusions.md)填写 `research/guide.json`，没有典故也记录核查结果。自定义调用 `submit.py` 的脚本要改用任务票据，并为审校传入实际覆盖范围。

## 安装

当前面向 **Apple Silicon Mac**。需要能读写本地文件、调度子智能体、检索资料、看图和听音频的 Codex 环境。先确认本机有 Git、uv、FFmpeg 和 ffprobe，以及 Xcode 命令行工具中的 Swift 编译器。画面识别用 macOS Vision，语音识别用 MLX。在线取片还可能需要 Node.js。IINA 用于可选播放检查。

### 让 Codex 安装

在 Codex 里发送这句。

> $skill-installer 请从 https://github.com/swjn2017USTC/Codex-Video-Subtitle-Skill 安装 `codex-video-subtitle-skill` 目录里的技能。

### 手动安装

也可以在终端执行下面的命令。已有同名目录时会保留原文件。更新时先比较版本，再替换完整技能目录。

```sh
git clone https://github.com/swjn2017USTC/Codex-Video-Subtitle-Skill.git
cd Codex-Video-Subtitle-Skill
dest="$HOME/.agents/skills/codex-video-subtitle-skill"
mkdir -p "$HOME/.agents/skills"
if [ ! -e "$dest" ] && [ ! -L "$dest" ]; then
  cp -R codex-video-subtitle-skill "$dest"
else
  echo "已有同名技能，已保留 $dest"
fi
```

只给一个工作区使用时，把同一个完整目录放到那个工作区的 `.agents/skills/` 下。重新打开 Codex，在影片工作区开始新会话。技能目录和存放影片的目录分开，升级技能不会要求搬动片源。

### 首次制作

告诉 Codex 工作区在哪，它会按[手册](codex-video-subtitle-skill/references/workflow.md)准备专用的 Python 3.12 环境。在本机测试中，两套模型约占 5.2 GiB，字库约占 40 MiB。首次准备需要联网，后续可以跨片复用。长片还要为片源、原帧、编码中间文件、两版成片和下载副本预留空间。

若想自己准备，可在**新建的专用工作区**执行下列命令。使用其他安装位置时调整 `skill`。已有环境先检查依赖，`uv pip sync` 会移除环境里未列入清单的包。

```sh
skill="$HOME/.agents/skills/codex-video-subtitle-skill"
export FILM_SUBTITLES_HOME="$HOME/Movies/film-subtitles"
mkdir -p "$FILM_SUBTITLES_HOME"
cd "$FILM_SUBTITLES_HOME"
uv venv --python 3.12 .venv
py="$PWD/.venv/bin/python"
uv pip sync --python "$py" "$skill/requirements.lock"
"$py" "$skill/scripts/fonts.py"
"$py" "$skill/scripts/models.py"
```

## 怎么用

示例里的片名和路径都可以替换。首次任务说清片名、年份、语言和来源。后续继续打开同一个影片工作区即可。

> 用 $codex-video-subtitle-skill 在 ~/Movies/film-subtitles 制作《车站》（2026）的中俄双语字幕。画面是 ~/Movies/picture.webm，原声音轨是 ~/Movies/sound.m4a。画面文字兼顾剧情和历史文化，必要时加简短译注。复核后还有疑点就另列清单，继续完成全片。

> 请处理《归途》上下两部。下面是两个我有权下载的公开链接。用能取得的最高画质和原声，统一两部的人名和术语。分部交付，另做一份合辑复核索引。

> 继续制作《车站》。先核对进度和已有材料，从上次中断处做下去。

> 复查下部 35 分钟左右那封信翻面后的第一行。能确认的内容补上字幕，更新成片、复核索引和下载副本，保留旧版。

> 只把《车站》当前版硬字幕视频补拷到下载目录。

## 会得到什么

每部影片放在 `films/拉丁转写或英文片名-年份/`。上下部各自计时，另有剪辑时分别登记。打开 `deliveries/current/` 可查看当前版，早期版本仍在 `v001/`、`v002/` 等目录里。

| 文件 | 用途 |
|---|---|
| MP4 | 保留原声，画面压入暖白中文、浅蓝原语、浅金画面译文和浅绿译注。播放时无需另装字体。 |
| MKV | 内含字体子集。可选双语完整版、双语精简版、简体中文、原语四轨。精简版保留画面译文，隐藏译注。 |
| `subtitles/` | 四套 ASS 和双语、中文、原语三套对白 SRT。 |
| `典故导览.html` | 按宗教、历史、政治、文学和语言双关等主题查注释、出处与导读线索，选择同版视频后可定位回看。 |
| `效率报告.md`、`效率报告.json` | 本版封存前的制作记录，含计时、重复工作和缓存命中情况。 |
| `观影索引.html` | 按台词、编号或关键词检索，点击定位到本版 MP4。 |
| `复核索引.html` | 按疑点对照原速和慢放音频、前后帧、局部补图、改稿理由和成片。分部影片有合辑。 |
| 对照稿、译注、疑点清单、验收报告 | 查看原语、译文、考证出处、未辨范围和文件检查结果。 |

直接用浏览器打开 HTML，移动时保留所在目录和相对路径。发布后还会在 `~/Downloads` 放一份校验过的独立 MP4，同名不同内容会另存。只想在项目里保留成片时，在请求中说明即可。

## 使用范围

- 目前在 Apple Silicon Mac 上用俄语样片做过完整流程验证。部分语言可交叉比对 Parakeet 和 Whisper，其他语言默认用 Whisper 不同切分复识。原文字体默认适合拉丁和西里尔字母。其他书写系统要先验证识别语言、字体覆盖、文字塑形和排版。
- 选帧结合场景变化、文字线索和定时补查。模糊字、快速切镜、遮挡和弱音都可能漏判。全长解码通过只表明媒体能读完。实际复听核图范围和未决项见每片记录。
- 只处理获准使用的材料。链接受登录、地区、版权和可用清晰度限制，必要时请改用有权处理的本地文件。请勿提供带口令、会话或临时签名的链接。识别在本机完成，Codex 译校会读取必要的文本、音频片段和图像。私密影片请先确认数据使用要求。

## 验证与许可

从仓库根目录运行测试。下面假设已设置 `FILM_SUBTITLES_HOME`，并在该目录准备好专用环境和字体。测试使用临时媒体和回环地址上的测试流，不需要真实电影。可选浏览器检查需本机 Chrome 和 Playwright。

```sh
"$FILM_SUBTITLES_HOME/.venv/bin/python" -m unittest discover -s tests -v
# 把 d 改为已交付的版本目录
d="$FILM_SUBTITLES_HOME/films/station-2026/deliveries/current"
uv run --no-project --python 3.12 --with playwright python tests/check_index.py "$d"
uv run --no-project --python 3.12 --with playwright python tests/check_review.py "$d/复核索引.html"
uv run --no-project --python 3.12 --with playwright python tests/check_allusions.py "$d"
```

本仓库的代码使用 [MIT 许可](LICENSE)。仓库不含影片、成片、真实字幕、模型权重或字体文件。默认字体来自 [Noto CJK](https://github.com/notofonts/noto-cjk) 和 [Golos Text](https://github.com/google/fonts/tree/main/ofl/golostext)，附 [Noto 许可](codex-video-subtitle-skill/assets/fonts/OFL-Noto.txt)和 [Golos 许可](codex-video-subtitle-skill/assets/fonts/OFL-Golos.txt)。[Parakeet](https://huggingface.co/mlx-community/parakeet-tdt-0.6b-v3)、[Whisper](https://huggingface.co/mlx-community/whisper-large-v3-mlx) 和其他第三方组件各自适用原许可。
