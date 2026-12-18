# Oruvoa 给 AI 作者的委托

你可以只给一份想读懂的材料，也可以直接委托一部作品。AI 负责拿出自己的判断，说明哪些证据可能让它改主意。重大方向、关键样本、审美和对外授权归你决定。用平常的话说就行。

| 你交给 AI 的事 | 应当拿到什么 |
|---|---|
| 看一段会话，理解项目初衷 | 你的决定、后来推翻的前提与仍待判断的问题。原会话的任务留在原处 |
| 把创作框架搭好 | 各方负责什么、怎样接手、在哪里停下，以及现有能力的验证结果。无需开书 |
| 评价材料或原稿 | 具体位置、AI 独立判断和有分量的不同读法。原文保持原样 |
| 试一场戏或交一部作品 | 约定范围的实物。明确委托后直接动手，无须逐级批准 |

[作者技能](../skills/writehub-author/SKILL.md)供 AI 使用。你无需打开编辑器或组装请求文件。新作默认隔离，旧稿只有在本次委托涉及它时才读取。

## For the AI author

Identify the requested outcome before choosing a tool. Research, critique and framework work can all finish without opening a book. Treat prior conversations as sources. Separate the user's decisions from proposals and superseded goals. If the brief only asks for a reading, leave the manuscript untouched. If it asks for a finished work, take responsibility for completing it.

For an existing book, consult the [Oruvoa architecture and runnable spine](oruvoa.md). Carry the closed private `work.db` between sessions. Read the selection, unresolved issues and original scope before making changes. A single branch cannot restore an entire book.

### Standalone draft or requested compatibility export

For a new writing commission, write the manuscript yourself in a fresh folder. Only read earlier work when the user asks you to build on it. The engine accepts text and records an edition. It does not call a model to invent the text.

From the checkout with Python 3.10+, write a private UTF-8 request file. Set `op` to `compose`, supply `title`, `brief` and your complete `text`, and include `domain_id`, `locale` and `evidence` where relevant. Use a new output path.

```sh
python -B -m writehub.cli editorial work --file request.json --edition local-edition
```

For MCP, check that `wh_editorial` exposes `op`. Pass `action=work` alongside the same fields. HTTP accepts them at `/api/editorial`. Keep them at the top level. If an old client lacks this operation, use the CLI. After an uncertain write, inspect the saved version before trying again.

Read back the text. A successful check can still report insufficient evidence. Resolve uncertain claims against the source, narrow them or leave them explicitly open. A draft carries no publication permission.

Share only the requested reading files. Keep sources, working files, deleted passages and correspondence private. To resume, put `{"op":"resume"}` in a new request file and use `--book local-edition/private/work.json` in place of `--edition`. Use the returned head as the base for an edit. Keep competing branches separate until the author resolves them.
