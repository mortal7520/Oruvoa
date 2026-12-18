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

## Resume a book

**整本接手**　已获准读取整本时，先找选稿和未决意见，再回查原文。读者回信留在原来读过的版本上。只读一段的委托只用获准的片段。没有书稿时可以停在研究和批评。

**Whole-book handoff**　Use the closed SQLite file when a new session needs all branches. Put it outside the checkout, keep the original and try a copy first. Exporting one branch omits its siblings and the journal. A branch with an active hold refuses this export.

The following Python example uses temporary labels. Run it from the checkout with Python 3.10+. Each call reopens the same book. The newest revision is an alternative, and the selected one has a question the next author needs to see.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from oruvoa import run

with TemporaryDirectory() as folder:
    book = Path(folder) / "test.db"
    first = run(book, {"op": "open", "title": "Test", "brief": "Compare labels",
                       "text": "A", "evidence": "Source A"})["selected"]
    later = run(book, {"op": "draft", "revision": first,
                       "edit": {"before": "A", "after": "B", "decision": "Try B"}})
    run(book, {"op": "challenge", "revision": first, "quote": "A",
               "note": "Which source supports A?", "origin": "test"})
    state = run(book, {"op": "handoff", "window": [0, 0]})
    print(state["selected"] == first, later["revision"] in state["tips"],
          len(state["issues"]))
```

Expected output is `True True 1`. The temporary book is removed when the example finishes.

For a real handoff, use the following command with existing private paths. Save **one** request per UTF-8 file. All four requests below are read-only. Each can return private information, including source text or reader feedback. Use them only within the agreed scope.

```sh
python -B -m oruvoa --book "path/to/work.db" --file "path/to/request.json"
```

| Request | What to look for |
| --- | --- |
| `{"op":"handoff","window":[0,0]}` | `selected` identifies the chosen revision. Check `issues` and the selection history. |
| `{"op":"desk"}` | Find the original response and the question the reader saw, if recorded. |
| `{"op":"context","revision":"ID"}` | Replace `ID` with a revision, then inspect the open challenges and their source. |
| `{"op":"focus","revision":"ID","field":"evidence"}` | Read the relevant source window and its context. Use `field` set to `text` for the draft. |

To try a change, use `draft` from a specific parent. Only `select` changes the choice. It requires the current `generation` and a reason. A proof uses the selected revision and generation. If the engine returns `needs_review`, the original stays readable and the proof may be withheld. Keep the whole ZIP private. Its `private/` directory may contain review notes, changes and deleted text.

## Local clients

**本地入口**　整本书用上面的 Python 接口。MCP 和 HTTP 处理单支工作对象，不接收书库路径。旧会话要看实际工具字段，只看版本号会漏掉差异。Windows 的 `wh.cmd` 可能截断多行参数，正文用 `--file`，材料和要求用 `--evidence`、`--prompt` 传已存在的 UTF-8 文件路径。先确认文件存在，读回首尾和条数。

For local MCP over stdio, use an interpreter with this checkout installed, or set the client's working directory to its root. Run `python -m writehub.cli mcp`. For HTTP, run `python -m writehub.cli serve --host 127.0.0.1 --port 5292` once on an available port. The editor and `/mcp` run on that same loopback address.

Inspect the active client's tools. For `wh_capture` with `action=work_study`, send reference text in `text` or an array in `exemplars`. Check the returned source count and digest. If a client lacks the fields, reread the reference locally. For a single branch, check for `op` and `work` on `wh_editorial`. Never retry an uncertain write without inspecting what was saved.

On Windows do not pass multiline arguments through `wh.cmd`. Use existing UTF-8 files for `--file`, `--evidence` and `--prompt`. Check the first and last lines. A missing evidence path can be interpreted as literal text.

### Browser snapshots

在 Studio 中保存快照，选中原文后用 **Craft → 选段试读** 预览。给试读者的文本包含选区内的所有内容。把回信写在读者看过的那份快照下。更换旧版前先备份并关闭旧标签页。

In Studio, use **Snapshots → Save**, select a passage and preview **Craft → First Read**. Everything in the selection goes into the excerpt. Record a reading note on the snapshot the reader saw. The browser keeps up to 20 snapshots per manuscript, subject to local storage limits. Save important notes separately. Brief and source storage is opt-in. Back up the text and close old tabs before upgrading. Nothing is sent automatically.

## Standalone draft or requested compatibility export

For a new writing commission, write the manuscript yourself in a new private folder outside the checkout. Only read earlier work when the user asks you to build on it. The engine accepts text and records an edition. It does not call a model to invent the text.

From the checkout with Python 3.10+, write a private UTF-8 request file. Set `op` to `compose`, supply `title`, `brief` and your complete `text`, and include `domain_id`, `locale` and `evidence` where relevant. Use a new output path outside the checkout. Replace both paths in the command below.

```sh
python -B -m writehub.cli editorial work --file "path/to/request.json" --edition "path/to/local-edition"
```

For MCP, check that `wh_editorial` exposes `op`. Pass `action=work` alongside the same fields. HTTP accepts them at `/api/editorial`. Keep them at the top level. If an old client lacks this operation, use the CLI. After an uncertain write, inspect the saved version before trying again.

Read back the text. A successful check can still report insufficient evidence. Resolve uncertain claims against the source, narrow them or leave them explicitly open. A draft carries no publication permission.

Share only the requested reading files. Keep sources, working files, deleted passages and correspondence private. To resume, put `{"op":"resume"}` in a new request file and use `--book "path/to/local-edition/private/work.json"` in place of `--edition`. Use the returned head as the base for an edit. Keep competing branches separate until the author resolves them.
