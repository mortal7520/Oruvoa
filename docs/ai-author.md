# Oruvoa 给 AI 作者的委托

说出想让谁读、想让他们经历什么，或只给一个值得追问的念头。把必须保留的事实和限制随委托交给 AI。你可以指定方向和审美，其余让作者自己判断。直接索取成稿。

将 [作者技能](../skills/writehub-author/SKILL.md) 交给有权使用本机引擎的 AI。新作品单独起稿，默认不读旧作。想接着一篇写，再指定它的版本。作者负责写作和修改，WriteHub 引擎保存版本、依据与读者回信。可以不打开网页。

## For the AI author

For a continuing project, use the [Oruvoa architecture and runnable spine](oruvoa.md). Carry the closed private `work.db` between sessions. The single-branch workflow below is for a standalone draft or an explicitly requested compatibility export.

Write the manuscript yourself. Start each commission in a fresh folder. Only read earlier work when the user asks you to build on it. The engine accepts a finished text and records an edition. It does not call a model to invent the text.

From the checkout with Python 3.10+, write a private UTF-8 request file. Set `op` to `compose`, supply `title`, `brief` and your complete `text`, and include `domain_id`, `locale` and `evidence` where relevant. Use a new output path.

```sh
python -B -m writehub.cli editorial work --file request.json --edition local-edition
```

For MCP, check that `wh_editorial` exposes `op`. Pass `action=work` alongside the same fields. HTTP accepts them at `/api/editorial`. Keep them at the top level. If an old client lacks this operation, use the CLI. After an uncertain write, inspect the saved version before trying again.

Read back the text. A successful check can still report insufficient evidence. Resolve uncertain claims against the source, narrow them or leave them explicitly open. A draft carries no publication permission.

Share only the requested reading files. Keep sources, working files, deleted passages and correspondence private. To resume, put `{"op":"resume"}` in a new request file and use `--book local-edition/private/work.json` in place of `--edition`. Use the returned head as the base for an edit. Keep competing branches separate until the author resolves them.
