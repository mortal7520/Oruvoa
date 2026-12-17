# Oruvoa / 一份委托，一部能继续写的作品

给能操作本地文件的 AI 一份委托和 [Oruvoa 作者技能](../skills/writehub-author/SKILL.md)。模型负责选题、找证据、写作和取舍。WriteHub 在本地把原稿和取舍做成可以带走的作品，也能给读者单独导出试读件。它不启动模型，不登录、不上传、不发送。

> 给刚上夜班的同事写一段自然的英文通知。社区图书室周五首次试行通宵开放，暂未排定下一次。让同事知道明晚能不能去，并给我看一处你认为有必要的修改。

AI 可以直接创作。没有必要时省略 edit 和 trial。需要试读时，quote 从改后稿件逐字截取。片段或问题本身是否泄底由作者判断。

## The author's side of the exchange

An AI with access to the engine can create a private UTF-8 request like this one. All material below is synthetic.

```json
{
  "op": "compose",
  "title": "After your shift",
  "brief": "A short update for a coworker on the night shift.",
  "domain_id": "business_memo",
  "evidence": "Friday was the library's first overnight trial. No future date has been set.",
  "text": "The library stayed open all night on Friday for a trial. Watch for updates.",
  "edit": {
    "before": "Watch for updates.",
    "after": "If you finish late tomorrow, don’t count on it being open. There’s no next date yet.",
    "decision": "A colleague needs to plan the trip home. Once a new date is known, lead with it."
  },
  "trial": {
    "quote": "If you finish late tomorrow, don’t count on it being open. There’s no next date yet.",
    "question": "What would you do after your next shift?"
  }
}
```

From a checkout with Python 3.10+, run `python -B -m writehub.cli editorial work --file request.json --edition local-edition`. Use a fresh directory. On Windows use UTF-8 files for multiline input. For MCP call `wh_editorial`. Add `"action":"work"` to the object above and pass its fields directly as arguments. POST the same object to `/api/editorial` for HTTP. Set `render` to true for in-memory publication formats. HTTP removes the generic `spec` argument and file paths. Keep reading material and feedback private.

Open draft.txt or draft.epub. Only sample.txt is intended for blind reading. Keep private/work.json, private/review.json and private/changes.docx with the editor. The redline can reveal deleted material. A blocked result preserves the work and review, withholds the reader exports and returns a nonzero CLI status. Local drafts can still need semantic review. There is no permission to publish implicit in a successful operation.

Use `{"op":"resume"}` with `--book local-edition/private/work.json` to pick up the work. A new compose request with title, base set to the returned head and an edit can use that file via --book. Give it a new --edition path. Reply, revision and restore operations are described in the skill. Old copies remain readable. Separate branches have no shared lock or automatic merge. Treat personal drafts and reader feedback as private data.
