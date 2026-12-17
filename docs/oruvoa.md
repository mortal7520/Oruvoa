# Oruvoa 作品主干

AI 作者通过标准输入或 UTF-8 文件调用本地 Python 3.10+。无需浏览器、登录、模型密钥或外部服务。人决定方向、审美和授权。由调用方的 AI 提交实际写法，工具只保管、核对、选择和交付。

```sh
python -B -m oruvoa --book book.db --file request.json
```

每次传一个 JSON 对象。不传 --file 时从标准输入读。退出 0 表示本次操作成功，退出 1 时读取 JSON 的错误或复核状态。只在受信任的私人目录打开自己的数据库。使用本包解压目录或完整仓库作为工作目录。现有 WriteHub 的安装包暂不包含此入口。

## 从委托到作者样书

同一 CLI 可按需选用以下操作。引用、请求文件和作品库均属私人材料。HTTP 和 MCP 的旧 work 对象不承载整本数据库。

| 操作 | 请求与边界 |
|---|---|
| pitch | 传 revision、reader、turn、test、fallback 和 anchors。每个锚点用 field 指定 brief 或 evidence，另传 quote，重复处给 start。定位只证明材料中有这段字。 |
| focus | 缺省读选中稿，可指定 revision。field 为 text、brief 或 evidence，start 和 size 按字符计。find 查找，下一次以 next_hit 作 start。angle.current 检查原有位置是否仍匹配。 |
| trace | 在已存证据的稿件中按 start 和 count 分页看机器判断。same_line_citations 是作者在同一行标记的资料，可能指向别的主张。检查整稿，任何一页都不给发布许可。 |
| learning | 沿所选或指定 revision 的祖先找最近一次正文有变化且附带方法的修改。before 和 after 是两个版本号。verified 为假，下一题还要检验。 |
| proof | 提交选中 revision、generation 和可选 trial 对象（quote、question，可带 start），在命令行附加 --edition 指向新 ZIP。遵守未决问题和核验结果。写包失败时试读记录可能已经保存，先查 handoff。整包给作者，读者正文和电子书在 reader 下，试读选段在 trial 下，private 只给授权编辑。 |

## 借鉴与取舍

参考[中文作家的创作谈](https://www.chinawriter.com.cn/n1/2022/0402/c405057-32390936.html)、[Sudowrite 的场景草拟](https://docs.sudowrite.com/using-sudowrite/1ow1qkGqof9rtcyGnrWUBS/scenes--draft/49p5MTVxTKkVFEC5rVUzpY)、[The Open Notebook 的报道编辑流程](https://www.theopennotebook.com/writers-guidelines/)和[英国政府对读者需求的界定](https://guidance.publishing.service.gov.uk/writing-to-gov-uk-standards/plan-manage-content/identify-user-needs/)。分别试验从材料转向创作、另起场景、保留事实出处和让收件人能采取行动。只参考方法，未引入这些服务或复用其文稿。

[STORM](https://github.com/stanford-oval/storm/tree/fb951af7744dab086e34962e9bc6fe878e145f83)（MIT）的多角度追问值得借鉴，已有 AI 调用者能提出相反假设，无需再部署模型和检索服务。[Zettlr](https://github.com/Zettlr/Zettlr/tree/0d6f36fccba5e75342b89dbde712177e6186fc91)（GPL-3.0）未引入。已归档的 [diff-match-patch](https://github.com/google/diff-match-patch/tree/62f2e689f498f9c92dbc588c58750addec9b1654)（Apache-2.0）也未引入。沿用 SQLite、现有版本比较和 WriteHub 的排印、核对及修订输出。无新增运行依赖。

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

## 从取材到回信

下表操作沿用同一本书。除 desk、react、play 和 outcome，其余操作都传 revision。deliver、edition 和 proof 另需与当前选择一致的 generation。SQLite 事务在单次调用结束时释放。CLI 与 Python run 使用相同的对象。

| 创作决定 | 操作 |
|---|---|
| 留下观察和读者问题 | observation 或 question 传 note 与 origin。可传 quote 和 start。question 会进入作者收件箱。draft 中的 question 另用于作者接力。 |
| 把判断定位到来源 | citation 传 quote、source_quote 和 origin。重复处用 start 和 source_start。正文和依据的位置都对上才保存，文字或位置变化需要复核。定位相符不能证明语义。 |
| 允许推翻或停止 | challenge 或 pause 传 note 和 origin。所在分支及其后续版本停止对读者输出。context 查看 unresolved，resolve 传 target 和 decision 记录处置。旧版自身的记录不因子版处置消失。 |
| 管理人物知情 | world 传 pov_character、chapter_num 和 secrets 对象数组，每项含 id、terms、known_by、revealed_in_chapter。最近一次设定沿分支生效，按字面检查当前正文。读 check.passed 判断是否泄密。 |
| 共同试写 | draft 可传 author 署名。compare 传 other 查看两个版本的正文变化和材料是否改变。署名只是调用者声明。 |
| 盲读 | blind 传 other、quote、other_quote、question。选段要唯一。返回 ticket、随机排列的 A 和 B 及问题。react 传 ticket、side、source、reaction。只把这份盲读结果给读者，不要提供私有数据库。 |
| 交付本地作品 | edition 的 format 可选 text、epub、fdx、interactive。content 分别为文本、Base64 电子书、FDX XML 或完整路径图。先写合规的 Fountain 稿再导出 FDX。每次记录版次编号和内容摘要。 |
| 阅读分支 | interactive 另传 routes 数组，每项是 quote、可选 start 和 choices。choices 将选项文字映射到零起算的段落下标。第一个段落是起点。向读者仅提供 play 结果，传 edition 与从起点开始的选项字符串数组 path。选项文字也需作者审阅。 |
| 接收传播反馈 | outcome 传 edition、event、origin、source、note。事件可为 read、retell、share、purchase、decline、question。来源标签为 self、model、human 或 platform。模型和自评不可登记分享或支付。所有事件都标为未核实。 |
| 让来信改变作品 | desk 查看整部作品的分支、已生成版次、inbox 和决策。respond 指定目标稿 revision、来信 target 和 decision，允许跨分支采纳或拒绝。原信仍指向原稿。 |
| 让方法接受反证 | 经授权将 method 结果中的 method 对象传给新作品的 lesson，附 reason、counterexample、outcome。结果可为 keep、narrow 或 retire。context 查看本分支记录。没有自动跨书传播。 |

context、desk、compare、handoff 和 export 都是作者私有视图。旧版 export 只保留该分支的 WriteHub 版本、意见与试读选段，无法承载新设定、引文关系、未决事项或阅读事件。要保留完整约束请携带整本数据库。请勿把旧格式当成出版许可。

## 边界与实现取舍

一部作品保存在一个 SQLite 文件里。停写、关闭所有连接后复制整本。若有日志文件，先用原目录正常打开并关闭，不能在写入中单独复制主文件。数据库与回信未加密。不同机器的副本不会自动同步。只交接一条分支可用 export，旧格式无法承载兄弟分支、选稿记录和未决问题。

一条 revision 指向一个父版本，依据随稿保存。多个子版本共享祖先。选稿历史独立追加，旧反馈按版本和原文位置绑定。SQL 事务保护单次选择，不跨进程持有写锁。跨作品不设共享记忆库。WriteHub 是现有写作与审查引擎，Oruvoa 只管理作品关系和交付范围。

沿用 [SQLite 事务](https://sqlite.org/atomiccommit.html) 与 Python 标准库，实测 SQLite 3.49.1，公共领域。参考 [LangGraph 1.3.4](https://github.com/langchain-ai/langgraph/tree/7e673f6171dc7550f0b357f24ac5dcb645ed4c62) 的检查点和跨会话记忆分工，MIT。用现有版本链完成接力，不引入另一套执行器。参考 [W3C Web Annotation 2017](https://www.w3.org/TR/2017/REC-annotation-model-20170223/) 对原文和位置的双重定位。未打包第三方实现。

人物检查和格式导出调用 WriteHub 本机引擎。记录的归属和事件参考 [W3C PROV 2013](https://www.w3.org/TR/2013/REC-prov-dm-20130430/)。比较过 [Ink](https://github.com/inkle/ink/tree/4011b8c0a01828c61dd2331613c1038a3a5f294b) 的 MIT 互动叙事引擎和 [Readium Web](https://github.com/readium/web/tree/737f11ce689adf77909795d83c0e8dd1fc5db434) 的 BSD-3-Clause 阅读工具。当前只在已核版本中选择原文段落，保留已有 Ink 和 EPUB 能力，不引入额外编译器、浏览器或阅读器服务。

这是本地主干。它不自动取材、代选模型、调度团队或发布。试读、方法借用均需授权。真实传播、付费、方法长期有效性仍需单独验证。
