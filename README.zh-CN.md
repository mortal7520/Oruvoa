<picture><source media="(prefers-color-scheme: dark)" srcset="assets/masthead-dark.svg"><img src="assets/masthead-light.svg" alt="Oruvoa"></picture>

<p align="center"><strong>你定方向和审美，AI 负责写作。</strong><br>Oruvoa 用 WriteHub 写作引擎保存每一稿、它的依据和读者的回信。</p>

<p align="center"><a href="docs/ai-author.md">交给 AI 一份委托</a> / <a href="https://mortal7520.github.io/Oruvoa/">打开编辑器</a> / <a href="#快速开始">快速开始</a> / <a href="https://github.com/mortal7520/Oruvoa/releases/latest">版本</a> / <a href="LICENSE">MIT</a> / <a href="README.md">English</a></p>

## 为什么做 Oruvoa

一位好编辑的影响，往往留在一本未经其手的书里。作者再次提笔时，已经懂得哪一处论断尚缺依据，哪里可以少写一句，哪里虽不工整，却最见自己的神采。

这也是我对 Oruvoa 的期许。让 AI 作者从每次取舍中学会判断，写出真正值得读、值得传播、值得付费的作品。

## 从一稿到下一稿

- **立意与谋篇**　分清写作要求、事实材料与参考样文。可先拟提纲，也可自由起笔，让结构在写作中成形。

- **事实与引文**　对照原始材料核查数字与引文。引用论文时，还可通过 DOI 核对题名，查询撤稿记录。

- **个人风格**　拿自己的作品与新稿对读。从整稿句长、段落节奏和常用词的变化，重新审视一篇文章的声音。

- **长篇叙事**　一处设定有变，可以追溯受影响的章节。依据人物视角与揭晓时点，检查故事是否提前泄露了秘密。

- **读者视角**　对照新旧稿，也可把本地记录的读者反馈转为下一轮试读的问题，看看当初让读者停下来的地方，改后是否依然费解。

## 开始使用

网页编辑器支持本地快照和 Markdown 导出。来源核对和长篇检查需要 Python 3.10+ 本地环境。

[快速开始](#快速开始) / [完整文档](#为什么升级到-writehub-v910)

<details><summary>试着把故事停在揭晓之前</summary>

在 Studio 里用 **Snapshots → Save** 留住这一稿。选中想给读者看的片段，点 **Craft → 选段试读**。核对预览里的原文和问题，只把下载的文本交给读者。写进选区的批注也会一并导出。

在读者看过的那一版下展开 **试读笔记**，记下谁读的、对方说了什么，再写下自己的取舍。试改一处，用 **Diff / Restore** 对照两稿。读者停了一下，也许正是你想要的效果。

笔记只随快照保存在这个浏览器里，独立于正文和试读文件。每篇保留最近 20 份快照，需要长期留存的笔记请另存。工具不会替你发送稿件。

在构思页勾选本机保留可在重开时找回该篇任务和材料。默认关闭。请只在可信设备上使用，取消勾选可清除这一份本机副本。

</details>

<details><summary>展开演示 / 润色一句话，保留原来的链接</summary>

在仓库根目录运行这条 Python 命令。这个例子里，本地命令行工具删掉了开头的套话，保留了原有的 Markdown 链接。

```sh
python -m writehub.cli polish --text "值得注意的是，文中的 [原始资料](https://example.org/) 可以直接下载。" --no-oss --json
```

实测输出节选，版本 [ba11fe0](https://github.com/mortal7520/Oruvoa/tree/ba11fe0c7752a5bca6c0c4e5a0253a73dffc5d38)

```json
{
  "polished_text": "文中的 [原始资料](https://example.org/) 可以直接下载。",
  "invariants_verified": true
}
```

</details>

---

## 为什么升级到 WriteHub v9.1.0

WriteHub v9.1.0 在 AST 强约束的 5 层 / 6 阶段架构之上，补齐了中英双语（`zh-CN` / `en-US`）本地化写作指引、清晰的核验边界，以及保守、以证据为前提的诊断流程，始终保留作者最终审定权：

1. **AST 强约束的 5 层 / 6 阶段骨架**：
   - `L1 writehub/kernel/` — 统一领域契约（`WritingTask`、`Diagnostic`、`StageResult`、`ArtifactBundle`）、14 模块 / 32 槽位声明式注册表与 4 态契约核验（`READY` / `DETACHED` / `DEGRADED` / `MISSING_CONTRACT`）、反向推导 `UsedBy` 影响面、库外审计回执与哈希链变更日志、带缓存与对白解析的 `DocumentIR`、增量 CJK Trigram SQLite FTS5 存储、仓库脱敏扫描与 AST 分层守卫。
   - `L2 writehub/connectors/` — 25 个本地开源引擎适配器（`ThreadPoolExecutor` 并行执行 + 内容哈希缓存、零静默截断）及 8 个可选本机生态桥接（`WebSearchCrawl`、`CollabHub`、`AnchorWheel`、`Ego-Lite`、`CuaDriver`、`Gmail`、`cf`、`NotebookLM`）。
   - `L3 writehub/stages/` — 6 个完全解耦的生命周期阶段，**阶段间零横向 import**：`intake`（采集与预写）、`knowledge`（知识库与习惯演化）、`truth`（来源边界与事实引文）、`craft`（中文审校润色与诊断）、`longform`（长文叙事与全书 RTM）、`publish`（语义出版与反馈记录）。
   - `L4 writehub/surfaces/` 与 `public/` — 极薄统一门面 `WriteHubService`、`wh` CLI、环回 HTTP `:5292` 与 `/.well-known/agent-card.json` A2A 卡片、12 个 MCP 工具、统一 LSP（`wh lsp --engine writehub`）、Hooks、TUI，以及支持按场景隔离的 4 阶段工作台（`1. Brief` / `2. Truth` / `3. Craft` / `4. Publish`）。
2. **确定性核验与诚实诊断（绝不绕过作者审定）**：
   - **Truth 阶段**：任务要求与证据来源隔离防火墙（区分 `assignment_prompt`、`evidence_text` 与 `exemplar` 样文）、保留限定条件条款并支持中英文涨跌极性与主题对齐的确定性 5 态事实核验（仅在显式开启 `--local-llm` 时接入本机环回 LLM 辅助）、副标题与 LaTeX 友好的 BibTeX/DOI 核验，以及 Retraction Watch + OpenAlex + Crossref 三层实时撤稿检查。对于措辞与原文不完全一致但通过确定性检查的 `SUPPORTED` 条目，会标记 `needs_semantic_review: true`，仍需人工语义复核。
   - **Craft 阶段**：小说角色对白豁免与软硬门禁分离、完整 6 维 Voice DNA 漂移检查、支持否定语境的结构化自查清单、仅报告事实的样文节奏对照、本地化作者自查提示，以及基于证据与不变量门禁的保守 `compare`、`pareto` 与 `gepa` 诊断。
   - **Longform 与 Publish 阶段**：叙事工艺事实提取与改章传播债务追踪、不截断全书级 `.md/.tex/.typ/.qmd` RTM（断链、包含 DAG、未定义缩写）、语义格式路由器（`pdf`/`docx`/`redline`/`epub`/`slides`/`wechat`/`screenplay`/`card` 并保留旧别名）、人工放行草稿箱与可选发布后反馈记录。外部投稿、发送或平台发布均在本工具之外独立完成。
3. **零运行时依赖与安全红线**：
   - 零 PyPI 运行时依赖（`dependencies = []`）、交付物不含受限传染协议、零中点符（`U+00B7`/`U+30FB`）、零静默结果截断，并保留 SSRF / CSRF / ReDoS / 路径沙箱隔离。

```mermaid
flowchart LR
    L1["L1 writehub/kernel\n领域契约 | 4态清单 | 缓存IR与对白 | CJK FTS5 | AST分层审计"]
    L2["L2 writehub/connectors\n25个本地开源引擎(并行+缓存) | 8个本机生态桥接"]
    S1["intake\n采集 / 侦察 / 预写 / 配方"]
    S2["knowledge\n知识库图谱 / 侧边栏改稿同步"]
    S3["truth\n来源边界 / 确定性事实 / 引文"]
    S4["craft\n中文审校润色 / 6维声纹 / Compare+Pareto+GEPA"]
    S5["longform\n长篇叙事 / 世界账本 / 全书RTM"]
    S6["publish\n语义路由 / DOCX / EPUB3 / 草稿箱 / 反馈"]
    L4["L4 writehub/surfaces + public/\n门面 | CLI | HTTP :5292 + A2A | 12 MCP | 统一LSP | 4阶段工作台"]

    L1 --> L2
    L1 --> S1 & S2 & S3 & S4 & S5 & S6
    L2 --> S1 & S2 & S3 & S4 & S5 & S6
    S1 & S2 & S3 & S4 & S5 & S6 --> L4
```

## 25 个本地开源引擎与 8 个可选生态桥接

所有外部引擎与生态桥接均在 [modules.json](modules.json) 中声明（SPDX 与 SHA-256 指纹见 [docs/provenance.json](docs/provenance.json)）。缺失或禁用的提供方会诚实降级并回报 `status: "unavailable"` 或 `DEGRADED`。

| 类别 | 引擎 / 桥接 | 在 WriteHub v9.1.0 中的职责 |
| --- | --- | --- |
| **并行质检（含缓存）** | `Harper`、`Vale`（8 大规则包）、`Lychee`、`AutoCorrect`、`rumdl`、`typos` | 并行英文语法与文风、异步断链/锚点检查、中英混排排版、Markdown AST 检查与拼写修复 |
| **格式转换与出版** | `Weavon`、`Typst`、`Tinymist`、`Typlite`、`Tylax`、`zhconv-rs`、`resvg`、`Ink`、`Marp`、`Wenyan`、`Afterwriting` | 沙箱化万能转换、GB/T 7714 PDF、Typst/LaTeX/MD 互转、SVG 转 PNG 卡片、幻灯片、公众号与剧本 PDF |
| **采集与本地 GPU** | `MarkItDown`、`Defuddle`、`wsc`、`yt-dlp`、`llama.cpp`、`ffmpeg` | 多源采集、环回本地 LLM（`/v1/chat/completions`）与困惑度、朗读节奏审校、音视频合成 |
| **可选本机生态桥接** | `WebSearchCrawl`、`CollabHub`、`AnchorWheel`、`Ego-Lite`、`CuaDriver`、`Gmail`、`cf`、`NotebookLM` | 实时任务侦察、跨模型盲审状态、侧边栏改稿自动回流 CIPHER、人工放行草稿箱投递 |

## 快速开始

仅需 **Python 3.10+**，无需安装任何 pip 运行时依赖。

```bash
git clone https://github.com/mortal7520/Oruvoa.git
cd Oruvoa
python -m writehub.cli fact verify --text "阅览室每天上午 9 点开放。" --evidence "阅览室每天上午 9 点开放。" --json
```

先看 `claims[0].verdict`。原句和资料一致时，结果是 `SUPPORTED`。只把 `--text` 里的 `9` 改成 `10`，再运行一次。结果会变成 `CONTRADICTED`，`evidence_quote` 会列出供你核对的原文。

下面的命令可以按需单独运行。请把 `draft.md`、`notes.md` 和 `refs.bib` 换成自己的稿件、资料和参考文献路径。先确认资料文件存在，否则 `--evidence` 会把文件名当作资料正文。部分命令需要额外工具或网络。

```bash
# 1. 检查 14 个收敛模块、25 个本地开源引擎与 8 个生态桥接状态
python -m writehub.cli module doctor --json

# 2. 并行质检（Harper + Vale 8包 + AutoCorrect + rumdl + typos + Lychee 断链 + SARIF 2.1.0）
python -m writehub.cli lint --file draft.md --domain technical_doc --links --sarif

# 3. 确定性事实核验与实时学术撤稿检查
python -m writehub.cli fact verify --file draft.md --evidence notes.md
python -m writehub.cli fact cite --file refs.bib --live-cite

# 4. 全书级多文件 RTM 审计（.md/.tex/.typ/.qmd）
python -m writehub.cli manuscript .

# 5. 语义格式出版（pdf / docx / redline / epub / slides / wechat / screenplay / card）
python -m writehub.cli publish docx --file draft.md --out draft.docx
python -m writehub.cli publish pdf --file draft.md --out draft.pdf

# 6. 启动 4 阶段本地工作台 + MCP + A2A 发现端点
python -m writehub.cli serve --host 127.0.0.1 --port 5292
```

### Windows 多行输入

在 Windows 上，多行草稿请通过 UTF-8 文件传入 `--file`，多行 `--evidence` 与 `--prompt` 请传入已存在的短本地 UTF-8 文件路径。这种用法可直接配合 `wh.cmd` 使用，无需更换启动器，也同样适用于 `python -m writehub.cli` 以及 wheel 安装生成的原生 `wh.exe` / `write-hub.exe`。

不要通过 `wh.cmd` 这类批处理包装脚本内联传入多行 `--text`、`--evidence` 或 `--prompt`，即使使用子进程参数列表也是如此。这些批处理参数中只要有任何一个包含内联换行，就可能静默丢弃第一行之后的内容并吞掉后续参数，甚至连 `--file` 也会被丢弃，最终返回零条主张且退出码仍为 `0`。若确实需要内联传入多行参数，请直接调用 `python -m writehub.cli` 或 wheel 安装生成的 `wh.exe` / `write-hub.exe`。

```powershell
python -m writehub.cli audit --file "draft.md" --evidence "notes.md" --domain business_memo --locale zh-CN --json
```

省略 `--file` 与 `--text` 时，也可以通过重定向 UTF-8 标准输入（`stdin`）传入正文。请确保输入端与 Python 双方均显式使用 UTF-8，不要依赖 Windows 默认 Shell 编码。

## v9.1.0 核心用法（中文）

支持的标准领域配置（`--domain`）包括：`technical_doc`、`academic`、`editorial_wechat`、`launch_marketing`、`ecommerce_ad`、`medical_clinical`、`gov_official`、`legal_patent`、`business_memo`、`fiction_novel`、`screenplay_av` 与 `everyday_bilingual`（同时兼容 `tech_security_report`、`wechat_article`、`ecommerce_listing`、`novel_male`、`newsletter` 等别名，均由现有 `writehub/kernel/profiles.py` 统一解析）。语言参数 `--locale` 支持 `zh-CN` 与 `en-US`（省略时按输入文本与领域自动判定）。

### 1. 预写规划与可选反馈（`intake prewrite`、`telemetry`）

- `intake prewrite`（也可通过 `editorial prewrite` 调用）支持 `--topic`、`--domain`、`--locale`、`--audience`、`--platform`、`--prompt`、`--evidence`、`--target-words`，严格区分写作要求（任务目标）、作者预设语境（受众与平台）和待核验素材（`pending_verification`）。
- 如需自由构思，给这两个预写命令加上 `--no-outline`，或在 Studio 选 Brief only。HTTP 和 MCP 用 `include_outline: false`。默认保留建议分节。关闭后 `sections` 为空，`outline_markdown` 仍保留任务、素材、试读问题和已选反馈。
- 网页取材默认只存链接。显式启用在线工具后，网页采集和范文调研共用 WSC 单页 HTTP 读取。遇到访问限制、明确缺损或无可用正文时，查看 `fetch.status`。该次读取不会写入网页笔记或计为范文。旧版 WSC 可能没有质量标记，引用前仍需人工对照原页。
- 可选参数 `--feedback-doc-id` 独立于常规大纲参数，且**必须同时显式传入非空 `--platform`**。开启后，预写最多读取该文档与平台对应的最近 **50** 条本地反馈记录，仅生成供改稿后人工试读复测的问题。
- `telemetry record` 与 `telemetry analyze`（`--doc-id`、`--platform`、`--metrics`、`--comments`）属于**可选、带噪声的粗粒度信号，绝不充当事实证据**。比率字段（`completion_rate` 与 `ctr`）接受 `0` 到 `1` 的小数或带百分号的字符串（例如 `"75%"`，而不是裸数字 `75`，超出范围的裸数字会被拒收并记入 `ignored_invalid_metrics`），汇总均值按有效记录等权平均（`unweighted_record_mean`）计算。
- `intake prewrite` **不支持** `--title`、`--genre`、`--style`、`--word-count`、`--language`，请改用 `--topic`、`--prompt`、`--target-words` 与 `--locale`。未登记的 `--domain`（例如 `article`）会回退到 `everyday_bilingual`。小说场景使用 `fiction_novel` 时解析为 `profile_id=fiction_novel` 与 `profile_family=fiction`（本变更同时支持 `novel` 与 `fiction` 别名，旧版 `9.1.0` 请使用标准值 `fiction_novel`）：

```bash
python -m writehub.cli intake prewrite --domain fiction_novel --locale zh-CN --platform 起点 --topic 雨夜来客 --json
```

### 2. 综合审计、确定性事实核验与作者自查（`audit`、`editorial reader_check`）

- `audit.review_summary` 单列检查范围和证据状态。仅跑 lint、缺材料、弃判或待核义时都可能 `passed=true`，它只说明已执行的自动检查没有阻断。匹配材料仍需核对原意、例外与引用。`reader_check` 是自查提示，实际记录从预写显式选取。审校不会授权发布。
- `audit` 支持 `--file` / `--text`、`--domain`、`--evidence`、`--prompt`、`--audience`、`--locale`、`--platform`、`--bib`、`--oss`、`--links`、`--live-cite`、`--sarif`、`--rdjsonl`、`--strict-review`。
- **仅列实际执行过的检查**：`executed_checks` 与 `reader_check.machine_checked_scope` 只包含本次真正运行过的项目（`lint`、`fact_verify`、`provenance_boundary`、`cite_check`、`dynamic_rubric`），跳过或已卸载的模块不会出现在列表中。单独调用 `editorial reader_check` 仅返回 `mode: "static_prompts_only"`，不包含 `machine_checked_scope`。
- **事实核验器为确定性实现**：按主题范围检查数值、单位、比较方向、正反极性与限定条件条款，不制造主观分数。证据中的原始限定条件必须在正文中保留，无法识别或与证据措辞不一致的表述会转交人工复核（通过确定性检查但非原文精确匹配时标记 `needs_semantic_review: true`，无法确定匹配时保守标记为未核验或弃权）。

### 3. 证据门禁对比、帕累托排序与 GEPA（`editorial compare`、`gpu pareto`、`gpu gepa`）

- `editorial compare`（`--file` / `--text`、`--draft-b`、`--evidence`、`--source-text`、`--domain`）与 `gpu pareto`（`--candidates`、`--evidence`、`--source-text`、`--domain`）采用保守的证据与不变量门禁诊断，不做启发式文风投票。其中 `semantic_judge_required: true` 与 `semantic_endorsement: false` 为 `editorial compare` 专用字段，`gpu pareto` 返回 `selection_status` 与 `recommended_index`。
- 只要存在需要保护的原稿，请传入 `--source-text`。显式 `source_text` 采用严格口径：除确保 frontmatter 与代码块、数学公式等受保护区段保持完好外，只要原稿发生任何改动（哪怕仅改动一个词或限定条件），都需要人工复核（`source_revision_requires_review`）。未提供原稿（省略 `--source-text`）时，与证据原文精确匹配且通过核验的草稿仍可获得诊断性选出结果。
- **保守诊断选择条件**：在满足上述严格 `source_text` 规则的前提下，诊断性选出要求文本非空、原稿不变量完好、无阻断级内置领域 lint 错误（不门禁审阅/建议项及外部 OSS lint），且所有主张在确定性核验中均为与证据原文精确匹配的 `SUPPORTED`（无 `needs_semantic_review`，无限定条件缺失，无未核验/冲突/弃权主张）。
- **不确定平局、弃权与 GEPA 候选保留**：缺少证据、truth 模块卸载、双方均未通过核验，或双方均获支撑但仍需人工语义判断时，`compare` 返回 `winner: "tie"`。`pareto` 在缺少证据、truth 卸载、未核验或措辞不一致、前沿存在多个可行候选，或出现两两循环时主动弃权（`recommended_index: null`）。`gpu gepa`（`--file`、`--evidence`、`--domain`、`--rounds`、`--local-llm`）始终以原稿作为严格 `source_text` 评估改写：生成的建议仅作为供作者审阅的候选项，原稿文本在 `best_text` 中保持保留，不会用已改动的改写稿自动替换原稿。常规带核验器运行在未决状态下返回 `preserved_original_uncertain` 且 `recommended_label: null`（不做虚假背书）；原稿触发硬失败时返回 `ok: false`（`all_candidates_failed_gate` 或 `original_failed_no_verified_candidate`）且 `recommended_label: null`，硬失败草稿绝不会被推荐。
- **独立辅助函数的历史纯数值诊断例外**：CLI 与服务层始终接入确定性事实核验器；仅直接调用独立 Python 函数且 `verify_fn=None` 时，才存在面向历史兼容的纯数值诊断例外——即 `compare_drafts_style_controlled` 面对纯数值证据时的 `bare_numeric_coverage_diagnostic`，以及 `pareto_rank_candidates` 在数值证据且调用方提供 `fact_preservation` 分数时的 `unverified_scored_numeric_diagnostic`（仍要求精确未遮罩证据匹配），二者均不构成语义背书。
- 以上流程均不取消作者审定，外部平台投稿或发布均与本工具相互独立。

### 中文自然示例

```bash
# 1. 记录可选的发布后读者反馈（比率请写 0..1 或 "75%"，不要写裸数字 75）
python -m writehub.cli telemetry record \
  --doc-id wechat-issue-01 --platform wechat \
  --metrics '{"completion_rate":"75%","ctr":0.12}' \
  --comments '["证据呢？我找不到实测来源。"]'

# 2. 生成中文本地化预写大纲，并按需附加历史反馈范围（需显式指定 --platform）
python -m writehub.cli intake prewrite \
  --topic "本地文档审校实践" --domain editorial_wechat --locale zh-CN \
  --audience "一线研发与技术编辑" --platform wechat \
  --feedback-doc-id wechat-issue-01 \
  --prompt "交代适用边界与实测口径" \
  --evidence notes.md --target-words 1500

# 3. 对照实测材料与写作要求执行综合审计
python -m writehub.cli audit \
  --file draft.md --domain editorial_wechat --locale zh-CN \
  --audience "一线研发与技术编辑" --platform wechat \
  --prompt "交代适用边界与实测口径" --evidence notes.md

# 4. 对比两版改稿，同时用 --source-text 保护原稿 frontmatter 与代码块
python -m writehub.cli editorial compare \
  --file draft_a.md --draft-b draft_b.md \
  --evidence notes.md --source-text orig.md --domain editorial_wechat

# 5. 保守帕累托候选排序或运行 GEPA（未加 --local-llm 时仅做排序不改写）
python -m writehub.cli gpu pareto \
  --candidates candidates.json --evidence notes.md --source-text orig.md --domain editorial_wechat
python -m writehub.cli gpu gepa \
  --file draft.md --evidence notes.md --domain editorial_wechat --rounds 2
```

## 在线离线模式与本机服务边界

- **公开静态 / 浏览器离线模式**（GitHub Pages 或未启动本地 `:5292` 时）：可离线使用多场景切换、浏览器 `localStorage` 快照、导出 `.md` 与本地选区差异对比。
- **本机环回服务（`python -m writehub.cli serve --host 127.0.0.1 --port 5292`）**：用于驱动 25 个本地开源引擎、SQLite 存储、本地知识库检索与图谱、CIPHER 规则、可选反馈记录、`/api/*`、`/mcp` 以及沙箱化 HTML/SVG/PNG/PDF/DOCX/EPUB 预览与导出。涉及本机磁盘读写或外发确认的操作（`bind`、`drift`、`load_retractions`、`wenyan_publish`、模块/槽位/记忆修改）仅限 CLI 与 stdio MCP。

### 本地工作台手工回归检查

无需额外浏览器测试框架，即可手工验证本地工作台的场景隔离与过时预览防护：

1. 启动 `python -m writehub.cli serve --host 127.0.0.1 --port 5292` 并打开 `http://127.0.0.1:5292/`，在场景 A 中填写正文、**1. Brief** 与 **2. Truth** 字段；点击 **+ Scene** 新建场景 B，确认场景 B 的 Brief、Evidence 与 References 均为空白且不带入场景 A 内容。
2. 切回场景 A，在 **4. Publish** 中点击 **Preview WeChat** 或 **Preview PDF/SVG** 渲染沙箱预览；切换到场景 B（或点击 **+ Scene**）时确认旧预览立即清空隐藏，再切回场景 A 重新预览后修改标题或正文，确认旧预览同样立即失效隐藏。
3. 在浏览器 DevTools 中对 `/api/publish` 施加网络限速/延迟，于场景 A 发起预览/导出（或在选区差异中点击 **CriticMarkup**），等待期间切换场景（含 A -> B -> A）或修改标题/正文，确认延迟返回的结果不会渲染过时预览、触发过时下载或应用过时差异。
4. 延迟 `/api/fact` 与 `/api/audit`，在场景 A 发起 **5-State Fact Check** 或 **Full Audit + Provenance**，等待期间修改正文、标题或 **2. Truth** 中的证据 / **1. Brief** 字段（或执行 A -> B -> A 场景切换），确认延迟返回的成功或报错结果均被丢弃，不会覆盖当前诊断面板。
5. 延迟 `/api/polish` 与 `/api/publish`（`critic_diff`）：在场景 A 发起 **Polish Selection** 后立即点击 **+ Scene** 切到场景 B，确认延迟返回的 `changed: false` 不会在场景 B 显示 `Already Clean` 或弹出过时差异；随后在场景 A 打开选区差异并点击 **CriticMarkup**，等待期间修改标题，确认过时的 CriticMarkup 结果不会出现且过时差异抽屉安全关闭。

### MCP 接入配置（12 个工具 + SEP-1865 工作台资源）

```json
{
  "mcpServers": {
    "write-hub": {
      "command": "python",
      "args": ["-m", "writehub.cli", "mcp"],
      "env": {
        "PYTHONUTF8": "1",
        "PYTHONPATH": "/path/to/Oruvoa"
      }
    }
  }
}
```

## 工程门禁、基准口径与安全加固

项目结构、交接方式和离线演练见 [Oruvoa 正式架构与作品主干](docs/oruvoa.md)。以下检查针对 WriteHub 引擎。

每次提交均在 **Ubuntu 与 Windows** 的 **Python 3.10 / 3.12** 矩阵上运行门禁：

```bash
python -m writehub.cli arch-audit --strict --json   # 5层AST守卫、零跨阶段导入、零墓碑复活、UI安全
python -m writehub.cli module verify --json         # 14/14 四态契约核验与库外审计回执
python -m writehub.cli eval --strict --json         # 离线黄金夹具套件（文风、确定性主张、引文与不变量）
python -m writehub.cli bench --iterations 60 --json # 默认仅测核心 lint 耗时（加 --oss 可附带外部 lint 子进程耗时）
python -m writehub.cli sanitize . --strict --json   # 零私密路径、零密钥、零受限协议、零中点符
python -m unittest discover -s tests -p "test_*.py" -v
```

- **基准口径说明**：`wh bench` 默认仅报告核心 lint 耗时（`measurement_scope: "core_lint_only"`，`use_oss=False`，短文档冷启动/热缓存/未见批次耗时），仅在显式传入 `--oss` 时附加外部 OSS lint 子进程耗时（`core_lint_and_oss_subprocesses`）。
- **本地安全加固（`127.0.0.1:5292`）**：环回 `Host`、`Origin`、`Sec-Fetch-Site`、`application/json` CSRF 校验、CSP + `X-Frame-Options: DENY`、`<iframe sandbox="">` 零脚本预览、`/mcp` 与 `/api/*` 等价权限隔离，以及 `weavon`/`lychee`/`resvg`/`inklecate` 沙箱边界防护，详见 [SECURITY.md](SECURITY.md)。
- **重构前归档**：v1-v6 历史版本完整保留在 [`archive/v6-monolith`](https://github.com/mortal7520/Oruvoa/tree/archive/v6-monolith)。

## 写作工艺参考阅读笔记

- 小说结尾的一个具体细节可以回头改变读者对前文的理解：[中国作家网](https://www.chinawriter.com.cn/n1/2021/0420/c405057-32082736.html)
- 报道与非虚构写作中单一信源的边界与局限：[新华网](https://www.xinhuanet.com/zgjx/2017-06/13/c_136359609_2.htm)
- 商业文案中关键限制与资格条件需要放在显著可见位置：[人民网](https://society.people.com.cn/n1/2026/0413/c1008-40699778.html)
