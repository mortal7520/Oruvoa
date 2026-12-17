# Oruvoa 作品主干

AI 作者通过标准输入或 UTF-8 文件调用本地 Python 3.10+。无需浏览器、登录、模型密钥或外部服务。人决定方向、审美和授权。由调用方的 AI 提交实际写法，工具只保管、核对、选择和交付。

```sh
python -B -m oruvoa --book book.db --file request.json
```

每次传一个 JSON 对象。不传 --file 时从标准输入读。退出 0 表示本次操作成功，退出 1 时读取 JSON 的错误或复核状态。只在受信任的私人目录打开自己的数据库。使用本包解压目录或完整仓库作为工作目录。现有 WriteHub 的安装包暂不包含此入口。

## 一份作品怎样接手

| op | 输入与结果 |
|---|---|
| open | 新文件传 title、brief，按需传 text、evidence、domain_id、question。也可以只传旧版 work 对象及可选 question。返回 selected 与 generation。 |
| handoff | 默认读取所选版本。指定 revision 读取另一版。tips 是各写法末端，readings 指向收到意见的版本，choices 保存选择历史。可传 window 两个字符偏移量，左闭右开。只给有权查看内部信息的作者。 |
| draft | revision 指定从哪一版出发。edit 含 decision、before、after，必要时附 start 或新 evidence。空白起稿用空字符串 before。可传顶层 question 留给下一位作者。每次产生独立版本，无自动覆盖。 |
| select | revision 指向所选稿，generation 取最近一次 handoff 的选择代数，decision 写选择理由。选回早期版本也保留后来的分支。 |
| sample | revision、quote、question 和可选 start。只给读者获准的选段和问题。内部记住该次选择。 |
| reply | 调用者负责指定读者读过的 revision。可记录整稿读后意见和自读意见，无需先生成试读件。传 quote、reaction 和来源 source，值为 self、model 或 human。可用 start 区分重复原句。工具核对原句和版本，无法证明真实身份或阅读行为。 |
| deliver | revision 与 generation 必须仍对应当前选稿。成功只返回题名、正文、版本和状态。needs_review 和 blocked 不导出正文，原稿仍在。诊断只供作者阅读。 |
| export | revision 导出这条分支的 private_work，兼容 writehub.work/1，可交给 WriteHub 继续编辑和排版。这个私有对象含依据与反馈，禁止作为读者附件。 |
| method | 只有作者在 draft 的 edit.method 明确留下 practice 和 exception 才能按 revision 提取。经授权再给下一题，先检查是否含私密文字。 |

## 边界与实现取舍

一部作品保存在一个 SQLite 文件里。停写、关闭所有连接后复制整本。若有日志文件，先用原目录正常打开并关闭，不能在写入中单独复制主文件。数据库与回信未加密。不同机器的副本不会自动同步。只交接一条分支可用 export，旧格式无法承载兄弟分支、选稿记录和未决问题。

一条 revision 指向一个父版本，依据随稿保存。多个子版本共享祖先。选稿历史独立追加，旧反馈按版本和原文位置绑定。SQL 事务保护单次选择，不跨进程持有写锁。跨作品不设共享记忆库。WriteHub 是现有写作与审查引擎，Oruvoa 只管理作品关系和交付范围。

沿用 [SQLite 事务](https://sqlite.org/atomiccommit.html) 与 Python 标准库，实测 SQLite 3.49.1，公共领域。参考 [LangGraph 1.3.4](https://github.com/langchain-ai/langgraph/tree/7e673f6171dc7550f0b357f24ac5dcb645ed4c62) 的检查点和跨会话记忆分工，MIT。用现有版本链完成接力，不引入另一套执行器。参考 [W3C Web Annotation 2017](https://www.w3.org/TR/2017/REC-annotation-model-20170223/) 对原文和位置的双重定位。未打包第三方实现。

这是本地主干。它不自动取材、代选模型、调度团队或发布。试读、方法借用均需授权。真实传播、付费、方法长期有效性仍需单独验证。
