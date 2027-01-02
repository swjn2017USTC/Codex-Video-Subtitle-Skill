# 分批协作、续做与效率记录

命令沿用[制作手册](workflow.md)的 `py`、`skill` 和独立影片目录 `f`。`v` 为本次版本，例如 `v001`。从实测结果找重复劳动，保留全片覆盖、独立审校、逐疑点听看和最终验收。

## 识别与派工

- `flow.py recognize` 默认并行处理声音与画面，主稿完成后可重叠执行复切和切句。资源紧张、异常或对照复跑时加 `--conservative`，串行执行相同检查。中断后先检查锁，使用原始参数续做。
- `work/pipeline.json` 中的 `ready` 只说明差异比对进度。`dispatch.py` 还会检查关联批次、术语、画面和资料是否齐全。等待中的批次不提前确认。全片识别结束前禁止合稿。
- `research/glossary.tsv` 首行为列名，首列为原语词项。跨场呼应可在 `research/scene-links.jsonl` 每行记录一项，如 `{"batches":["01","07"],"terms":["station"],"sources":["context.md"]}`。来源相对本部 `research`，批号保留前导零。
- 每批每阶段开工前重新取任务包，保留当时的 `ticket`。先读包内文件、相邻场景、术语和对应证据，按需回到完整材料。包中的 `full` 列出常用路径。将批次与路径分给各自负责的子智能体，避免反复转贴全文。
- `scenes` 给出连续对白范围及风险线索。`light-medium` 仅供普通初译候选。模型分歧、数量、否定、跨场指代、专名、典故、画面证据和反复返工优先调高。审校、终审和证据裁定使用高能力配置。提示只能辅助判断，识别不确定或无法选择模型时沿用高能力配置，可用 `--strong` 强制调高建议。脚本不启动模型，不自动消耗外部接口额度。

```sh
v=v001
batch=01
stage=draft
"$py" "$skill/scripts/dispatch.py" "$f" "$v" status
"$py" "$skill/scripts/dispatch.py" "$f" "$v" "$stage" "$batch"
```

## 提交与改稿

初译提交全批。多人共同初译时用可重复的 `--contributor` 登记其余实际参与者。独立审校不允许任何初译者自审。审校及终审须显式确认全部读过的编号范围，如 `--covered 1-18,20`，恰好覆盖该批且不重复。只写改动，每处都说明依据，确实无改动才提交空文件。票据及范围记录无法代替真实审读。

详见[制作手册第 4 节](workflow.md)。证据、上游译稿或相关资料改变时重取任务包，复查受影响的批次和关联场景，按顺序重新提交。不得换票后直接重交旧答案。`status` 中的 `hold` 需查明原因，`legacy-coverage-unknown` 表示旧记录无法证明新版逐条覆盖。原交付仍可查验，重做涉及的旧批次从初译起按新协议补审。保留旧版本及证据。

## 比较与回退

`flow.py` 在 `efficiency/<版本>/` 记录主要步骤的时间、失败和缓存命中。交付的 `效率报告.md` 与 JSON 是封版前快照。完整观测报告留在工作区。重叠时段合并，未记录的间隙单列。脚本不读取账户或会话记录。

可用 `efficiency.py record "$f" "$v"` 从标准输入逐行追加 JSON。每条需要唯一 `id`、`kind`、`stage`、`status`、以 Unix 秒计的 `start` 与 `end`。例如下列虚构记录仅演示格式。

```json
{"id":"review-01","kind":"agent","stage":"review","batch":"01","status":"ok","start":100,"end":150}
```

- 记录可核实的模型、推理强度和用量。可选字段见 `scripts/efficiency.py` 的 `TEXT` 和 `METRICS`。仅用简短代号，切勿写入正文、凭据、链接或账号。互斥分项用 `scope=exclusive`，整版总数用 `kind=total` 和 `scope=inclusive`。记录 `quota` 还须注明 `quota_unit`。未知值省略，禁止按耗时推算额度或把分项重复加到总数上。
- 确认质量下降时记录 `status=regression`，停止有问题的优化并补审。开放的问题会阻止成片发布。重新验收后另记 `kind=policy`、`stage=reverified`、`status=ok` 和原记录的 `resolved_id`。不删除旧记录。
- 实际验收通过后才用 `report "$f" "$v" --quality passed --task first` 生成验后报告。修订用 `revision`，恢复用 `restore`。可附 `--baseline "$baseline"` 指向另一份同任务、同语种且验收通过的报告 JSON。比较前再核对时长、密度、难度、用量单位和覆盖范围。不能据一次缓存复用声称普遍提速或额度节省。
