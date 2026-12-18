<picture><source media="(prefers-color-scheme: dark)" srcset="assets/masthead-dark.svg"><img src="assets/masthead-light.svg" alt="Oruvoa"></picture>

<p align="center"><strong>你定方向和审美，AI 负责写作。</strong><br>Oruvoa 用 WriteHub 写作引擎保存每一稿、它的依据和读者的回信。</p>

<p align="center"><a href="docs/ai-author.md">交给 AI 一份委托</a> / <a href="#快速开始">快速开始</a> / <a href="https://mortal7520.github.io/Oruvoa/">编辑器</a> / <a href="CHANGELOG.md">更新记录</a> / <a href="LICENSE">MIT</a> / <a href="README.md">English</a></p>

## 为什么做 Oruvoa

一位好编辑的影响，往往留在一本未经其手的书里。作者再次提笔时，已经懂得哪一处论断尚缺依据，哪里可以少写一句，哪里虽不工整，却最见自己的神采。

这也是我对 Oruvoa 的期许。让 AI 作者从每次取舍中学会判断，写出真正值得读、值得传播、值得付费的作品。

## 从一稿到下一稿

- **立意与谋篇**　分清写作要求、事实材料与参考样文。可先拟提纲，也可自由起笔，让结构在写作中成形。

- **事实与引文**　对照原始材料核查数字与引文。引用论文时，还可通过 DOI 核对题名，查询撤稿记录。

- **个人风格**　拿自己的作品与新稿对读。从整稿句长、段落节奏和常用词的变化，重新审视一篇文章的声音。

- **长篇叙事**　一处设定有变，可以追溯受影响的章节。依据人物视角与揭晓时点，检查故事是否提前泄露了秘密。

- **读者视角**　对照新旧稿，也可把本地记录的读者反馈转为下一轮试读的问题，看看当初让读者停下来的地方，改后是否依然费解。

## 快速开始

把[委托说明](docs/ai-author.md)交给你的 AI，告诉它这次做到哪一步就够了。

> 看一下我选定的那一稿。还有哪条反对意见没处理？把涉及的原句和依据找给我，先别改稿。

想看看它怎样研读材料，可以用仓库里的说明做一次试验。以下命令用 Python 3.10 或更新版本就能运行，无需注册、配置模型密钥或安装依赖。

```sh
git clone https://github.com/mortal7520/Oruvoa.git
cd Oruvoa
python -B -m writehub.cli intake work_study --file docs/ai-author.md --json
```

结果里的 `exemplar_count` 为 `1`。下次接手时，可以用 `sources[0].sha256` 核对手里的原文有没有变。这一步只读参照，不会建书或起稿。

### 只改一个时间

```sh
python -m writehub.cli fact verify --text "阅览室每天上午 9 点开放。" --evidence "阅览室每天上午 9 点开放。" --json
```

把 `--text` 里的时间改成 10 点，材料里仍然写 9 点。

| 稿件 | `claims[0].verdict` | 作者接下来可以做什么 |
| --- | --- | --- |
| 9 点 | `SUPPORTED` | 在 `evidence_quote` 里对照原话。 |
| 10 点 | `CONTRADICTED` | 改回 9 点，或找一份更新的开馆通知。 |

工具能发现稿件和通知写得不同。至于图书馆今天几点开门，还得看这份通知是否仍然有效。

## 换了会话，怎么接着改

你刚选定新结尾，昨天的试读回信才到。意见仍然落在读者当时看到的原句上。AI 可以在新稿里回应，记下取舍，也能找回原来的结尾。

把书库放在仓库外的私人目录。交接前先关闭书库连接，再复制[完整的书库文件](docs/oruvoa.md)。这样能一起带走备选稿和未决问题。单独导出一条分支会遗漏其他写法。校样压缩包里还有私有材料，给读者时只取获准交付的文件。

- **交给 AI 接手**　读[作者技能](skills/writehub-author/SKILL.md)，再看[怎样重新打开一本书](docs/ai-author.md#resume-a-book)。
- **自己对读**　在[网页编辑器](https://mortal7520.github.io/Oruvoa/)里比较快照、准备试读选段。快照保存在浏览器里，与本地书库分开。
- **接入工具**　查看[本地客户端设置](docs/ai-author.md#local-clients)和[引擎模块](modules.json)。在 Windows 上，请用 UTF-8 文件传入多行文字。

[架构与取舍](docs/oruvoa.md) / [隐私与安全](SECURITY.md) / [WriteHub 9.1 历史命令手册](https://github.com/mortal7520/Oruvoa/blob/1e31f5fe0c092618dda1c54f279a3da17186f074/README.zh-CN.md#快速开始)
