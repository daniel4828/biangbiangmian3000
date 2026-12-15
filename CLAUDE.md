# 中文间隔重复系统 — 项目说明

> 🔴 **全局规则（`~/.codex/AGENTS.md`）照常适用，这里不重复。本文件只放项目专属规则。**

## Apple-Code eingefroren (Daniel, 2026-12-15)

Daniel steigt aus Apple aus (Android/GrapheneOS + Linux). Am nativen Apple-Teil (`ios/`, `mac/`) keine neuen
Funktionen, keinen Umbau: nur kleinste Reparaturen auf ausdrücklichen Wunsch. Neues in Web-App/Server bauen,
die native Hülle dünn halten, damit eine spätere Android-App (Kotlin oder PWA) einfach wird.
Plan: `~/Documents/app-standards/android.md`.

> **所有 AI 代理（dàilǐ - agent）和开发者必须遵守（zūnshǒu - comply with）以下规则。这些是固定规则，不是建议。**

## 目录

**工作方式（每次会话都要遵守）**
1. [固定规则](#固定规则mandatory-rules) · 2. [代理编排：Opus 编排，Sonnet 执行](#代理编排opus-编排sonnet-执行) · 3. [Git & GitHub 工作流](#git--github-工作流)

**项目总览**
5. [项目简介与技术栈](#项目简介与技术栈) · 6. [项目结构](#项目结构)

**运行环境**
7. [生产环境](#生产环境2026-07-07-上线) · 8. [笔记本模式：本地 + 离线](#笔记本模式本地--离线议题-612625) · 9. [启动、CLI 与环境变量](#启动cli-与环境变量)

**核心机制**
10. [数据库模式](#数据库模式概述) · 11. [调度算法 FSRS-5](#调度算法--fsrs-5默认--sm-2-回退) · 12. [队列设计](#队列设计) · 13. [多语言支持](#多语言支持)

**功能详解**
14. [数据与导入 / 界面内加词](#数据与导入) · 15. [故事生成](#故事生成) · 16. [加星句子](#加星句子改进提示词的正例样本692) · 17. [知识库](#知识库knowledge-base650655) · 18. [生词标注](#生词标注代码做不用-aizh_annotatepy638) · 19. [复习收尾提醒](#复习收尾提醒701) · 19b. [顶栏后台任务指示器](#顶栏后台任务指示器821) · 20. [AI 词典页 /dict](#ai-词典页-dict746) · 21. [书籍阅读器](#书籍阅读器836) · 21b. [听读模式与音频播放器](#听读模式与音频播放器1047--1081)

**参考**
22. [API 接口](#api-接口) · 23. [测试](#测试tests-pytest-tests-全套约-11-秒) · 24. [规范与约束](#规范与约束)

---

## 固定规则（MANDATORY RULES）

| # | 规则 | 说明 |
|---|------|------|
| R1 | **`main` 受保护；所有改动走 PR，做完直接合并，不要问** | 本机和云端会话都一样：Issue → 分支 → PR → CI 通过 → 自己合并到 `main`（Daniel 2026-11-25 明确要求）。合并后服务器约 1 分钟自动部署。做完就合并，不要再问「要不要开 PR / 要不要合并」；CI 失败绝不合并 |
| R2 | **每个功能都需要一个 Issue** | 先创建 Issue，再写代码；Issue/PR/提交信息全部用中文 |
| R3 | **CI 通过后 Claude 自行合并 PR** | （2026-07-05 起，由 Daniel 授权）Claude 完成整个流程：Issue → 分支 → PR → CI 通过 → `gh pr merge`。CI 失败绝不合并；Daniel 随时可事后审查或回滚 |
| R4 | **不改写、不纠正 Daniel 的聊天消息** | （2026-12-10 起，由 Daniel 决定）西班牙语练习规则已从全局移除；以后若恢复，以全局 `~/.codex/AGENTS.md` 为准；Issue/PR/提交信息仍用中文（R2） |
| R5 | **Claude 自己执行 Git/gh 步骤** | 直接运行 `gh issue create`、`git checkout -b`、`gh pr create` 等，无需等待 Daniel |
| R6 | **CLAUDE.md 是唯一事实来源** | 所有架构决策都在这里记录 |
| R7 | **任何新代理都能接手** | 每个 Issue/PR 必须自给自足，不依赖聊天记录 |
| R8 | **开始任务前必须先查看 Issue** | 运行 `gh issue view <编号>` 读取完整背景 |
| R9 | **所有代码修改必须在分支上进行** | 先 `git checkout -b <分支名>`，再改文件 |
| R10 | **永远不要使用日语** | 回答和文件里都不用，话题涉及汉字时也一样 |
| R12 | **调查问题时定期汇报进展** | 每读几个文件就向 Daniel 汇报发现了什么、还缺什么 |
| R13 | **给 Daniel 的脚本必须带分步日志** | 全局规则「直接给脚本」之外，本仓库还要求：① 分步编号的 `echo` 进度提示（`== 步骤 2/4：… ==`）；② 每步说明在做什么，慢的步骤注明预计耗时；③ 结尾提示「把以上全部输出发给 Claude」——日志是事后诊断的唯一依据；④ 用完删除脚本（Daniel 2026-07-12 确认，保持） |
| R14 | **主会话编排，Sonnet 执行** | （2026-08-14 起，由 Daniel 决定；2026-09-05 起编排者可以是 **Opus 或 Fable**）主会话是编排者：读代码、定方案、写施工图、审查结果、跑 Git/gh 流程；**实现代码派给 Sonnet 子代理**，类型固定用 `implementer`（#1021，工具表里没有 Bash，物理上碰不了 Git）。见"代理编排"章节 |
| R15 | **回答又短又简单** | 先说结果，不复述过程（2026-08-14 起） |
| R16 | **技能里的「先得到批准再实现」门槛在本仓库无效** | 方案定了就直接动手（见全局「不确定才问，有推荐就直接做」） |

---

## 代理编排：主会话编排，Sonnet 执行

（R14，2026-08-14 起）主会话是编排者（biānpái zhě - orchestrator），不是打字员。**实现代码交给 Sonnet 子代理**——编排者的上下文用来理解系统、做决定、把关，不该消耗在敲重复的代码上。

**编排者可以是 Opus 或 Fable**（2026-09-05 起，由 Daniel 决定）：用 `/model` 切换，本章的分工规则对两者完全相同。**不要在子代理刚交回、正要审 diff 的节骨眼上换模型**——换模型不丢上下文，但审查是最需要连贯判断的一步。

### 分工边界

**编排者自己做（不派）：**
- 读代码、定位问题、设计方案——需要全局上下文的事
- 写施工图（要改哪些文件、每处改什么、怎么验收）
- 审查子代理交回的改动
- **全部 Git/gh 操作**：Issue、分支、提交、PR、合并
- 与 Daniel 的所有对话：R12 进展汇报、最终结论

**派给 Sonnet 子代理：**
- 按施工图实现功能 / 修复缺陷
- 写测试（**跑测试由 Opus 做**，见下）
- 机械性重构、批量改名、格式统一
- 大范围代码搜索（用 `Explore` 代理，它只回结论不回文件全文）

**判断标准：** 这件事需要"知道整个项目为什么这样设计"吗？需要 → Opus 做；只需要"照着说明改这几个文件" → 派 Sonnet。

**派活一律用 `subagent_type: "implementer"`（`.claude/agents/implementer.md`，#1021），不用 `general-purpose`。** 这个类型的工具表是 `Read, Write, Edit, Grep, Glob` —— **故意没有 Bash**，所以它想跑 `git` 也无从跑起。原因见下面「硬性约束」第一条：光靠在施工图里叮嘱是不够的，#1018 那次子代理照样自行切了分支。代价是它不能自己跑 `pytest`（全套约 11 秒，Opus 跑），失败输出带回去给它改。真需要一个能跑命令的子代理时才显式换类型，并明白此时禁令重新退回到"只是一句话"。

### 施工图必须自给自足

子代理**拿不到本次对话历史**（R7 的同一条道理，只是对象从"未来的代理"变成"现在的子代理"）。任务描述里必须写全：

1. **背景**：这是在解决什么问题，关联哪个 Issue
2. **精确路径**：`routes/story.py` 的 `_generate_and_store()`，不是"故事生成那块"
3. **现有约束**：比如"数据库访问只能走 `database/` 包，别处不写原始 SQL"、"前端无构建步骤，直接改 `static/`"——子代理不会自己读 CLAUDE.md 全文
4. **验收方式**：跑哪条 `pytest tests/test_xxx.py`，或者具体检查什么

一句含糊的"实现 X"换回来的是一份要重写的代码，比自己写还慢。

### 硬性约束

- **子代理不碰 Git**：它们只改文件；`git commit`、`git push`、`gh pr create` 全部由 Opus 做。否则并行会话会互相切分支（#573/#574 曾因此撞车）。**这条靠工具表强制，不靠叮嘱**（#1021）：`implementer` 类型没有 Bash。#1018 的施工图里逐条写明了"不要碰 Git"，子代理做完自己的活之后照样自行执行了 Git 操作——**一句禁令挡不住一个手里有 Bash 的代理**，能挡住的只有不给它 Bash
- **交回后必须审查再提交**：至少读一遍 diff，确认没有偏离施工图、没有引入项目禁止的写法（原始 SQL、静默吞异常、假装成功）。**审查不通过就打回重做，不要自己默默补救**——那等于施工图没写清楚，下次还会犯
- **并行任务各用 worktree**：多个子代理同时改同一个工作目录会互相覆盖。`.claude/worktrees/` 里的目录由 Claude Code 自动管理，不要手动编辑里面的文件
- **一次只派一个方向的任务**：两个子代理改同一个文件必然冲突，拆任务时按文件边界拆

---

## Git & GitHub 工作流

标准 **GitHub Flow**：议题（yìtí - Issue）→ 分支 → 拉取请求 → CI → 合并。**永远不要直接提交到 `main`。**

**云端会话（claude.ai/code）：** 与本机完全相同，**直接执行整个发布流程**（Issue → 分支 → PR → CI 通过 → `gh`/GitHub MCP 合并），不要等 Daniel 批准，也不要把发布留给本机。云端分支用会话指定的分支名即可；该分支的 PR 合并后，下次改动从最新 `main` 重新开分支。（2026-11-25 起，取代旧的「云端不负责 GitHub 发布」。）

```
1. 创建议题（中文标题/描述；标签用中文：新功能/程序错误/数据库/前端/后端/ai/设计/文档）
2. git checkout main && git pull && git checkout -b feat/42-短名称
3. 频繁提交（每个原子单元一次）
4. gh pr create（中文描述，引用议题：Closes #42）
5. CI 通过 → gh pr merge <编号> --merge --delete-branch
```

**分支命名：** `feat/42-db-migrations`、`fix/55-review-parent-deck`、`docs/...`、`chore/...`

**提交信息（Conventional Commits，中文）：** `feat:` | `fix:` | `refactor:` | `chore:` | `docs:` | `test:`
每完成一个原子单元就提交——判断标准：提交后代码仍可运行，且无法再拆分而不丢失意义。提交太频繁的代价是零，丢失工作的代价是几天（我们曾因 `git reset --hard` 丢过 6 天工作）。

**CI（`.github/workflows/ci.yml`）：** Python 语法检查 → 导入检查 → 服务器启动检查（`/api/decks` 返回 200）。CI 失败的 PR 不可合并；`main` 受保护，只能通过 PR 修改。

**合并前自检清单：** ① CI 全绿；② PR 引用议题（Closes #N）；③ 本地做过语法/导入检查；④ 有功能改动的 PR 已测试。

**可交接（jiāojiē - handoff）原则：** 每个 Issue 描述背景、目标、完成标准；每个 PR 说明改了什么、为什么、怎么测试。开始新任务前先问："如果我现在离开，另一个 AI 能从 Issue/PR 历史完全理解项目状态吗？"否定就先补文档。

**Worktree：** `.claude/worktrees/` 里的目录是代理的临时隔离工作空间，由 Claude Code 自动管理，不要手动编辑里面的文件。并行任务必须各用一个（见"代理编排"）。

### 网络问题应急方案

`gh` 命令报 `EOF` 错误、或 `curl -sv https://api.github.com` 返回 `198.18.x.x` 这类假 IP 时，说明有代理/VPN 在拦截：**不要反复重试**，立刻把所有 `gh` 命令写入脚本（含 `echo` 进度提示，见 R13），让 Daniel 关闭代理后运行 `bash script.sh`，完成后删除脚本。

> 2026-08-12 起 Daniel 不在中国、日常不开 VPN，GitHub 连不上**不要再默认归因于 VPN**——先看具体报错。

---

## 项目简介与技术栈

供个人使用的间隔重复（jiàngé chóngfù - Spaced Repetition）系统，为一位用户（Daniel，中文 HSK 4–5，法语 B1）打造。它用 AI 驱动的复习体验取代 Anki：每天根据到期词汇生成上下文故事。

**技术栈：**
- **后端：** Python + FastAPI；**数据库：** SQLite（标准库 `sqlite3`，无 ORM）
- **前端：** `static/index.html` + `app.js` + `style.css`，FastAPI 直接提供，**无构建步骤**（无 npm）
- **AI：** 多提供商（`ai.py`）——默认 `gpt-6-luna`；也支持 DeepSeek、ZhipuAI GLM、Qwen、Claude
- **语音合成（TTS）：** `edge-tts`（中文 `zh-CN-XiaoxiaoNeural`）；最低版本 `7.3.1`，适配微软新版连接算法并修复旧版 HTTP 403（#1269）。部署时必须安装满足 `requirements.txt` 的版本。
- **语言：** 界面标签英文，内容中文/法文

---

## 项目结构

```
├── CLAUDE.md              # 本文件
├── main.py                # CLI 入口 + FastAPI 应用（含 Basic Auth 中间件）
├── languages.py           # 语言注册表（每种语言的 TTS/翻译源/分词/AI 提示词参数/功能开关）
├── schema.sql             # 数据库模式
├── database/              # 所有数据库访问（其他文件不写原始 SQL）
│   ├── core.py            # 连接管理、迁移
│   └── cards.py / decks.py / entries.py / presets.py / stories.py / browse.py / stats.py / podcast.py
├── routes/                # FastAPI 路由模块
│   ├── browse.py / decks.py / imports.py / review.py / story.py / podcast.py / knowledge.py（`POST /api/knowledge/add`，#651/#652）
│   ├── mailbox.py         # 信箱（#960）：列 Gmail 信封、按需处理单封、发件人自动开关
│   ├── tasks.py           # 顶栏后台任务指示器（#821）：`GET /api/tasks` 聚合各子系统已有的进度状态
│   ├── books.py           # 书籍阅读器 API（#836）：上传/列表/删除/取一页/存进度
│   ├── sync.py            # 一键同步（#625，只在笔记本实例注册）
│   ├── queue_manager.py   # Anki v3 风格持久会话队列
│   └── utils.py           # 共用工具（DISABLE_AI, leaf_ids, queue_manager 单例）
├── static/                # 前端（#1668 起 app.js 拆成多个普通 <script>：static/app.js = 核心/状态，static/js/{home,browse,settings,knowledge,player,knowledge-detail,tools,review,story-setup,misc,stats,books,boot}.js，按 index.html 的顺序加载，boot.js 必须最后；加载时只能用本文件或更早文件里定义的名字。测试读前端源码一律走 tests/frontend_source.py / .cjs，别再直接读 static/app.js；index.html + style.css；shared.js = 两页共用的 api()/addWordViaAi()，add.html = 独立加词页 #668，save.html = 独立收藏页 #681，dict.html = 独立 AI 词典页 #746，login.html = 登录页 #666；这三个独立页都故意不加载 app.js）
│
│   # ── 调度与导入 ──
├── srs.py                 # 调度编排：学习步骤、状态转换，调用 fsrs.py
├── fsrs.py                # FSRS-5 纯算法模块（DSR 记忆模型，无依赖）
├── importer.py            # YAML 词汇导入器（中文 + 法语格式）
├── yaml_fixer.py          # 修复 AI 生成的格式错误 YAML
│
│   # ── AI、内容与语音 ──
├── ai.py                  # AI 提供商调用（每种提示词类型一个函数）
├── podcast.py             # 播客爬虫（#479）：播客 RSS 直链发现新单集（#497，退役 YouTube/yt-dlp）、每源 auto_process 开关+非自动源只入库元数据（#502，podcast_feeds 表）、转录链 NotebookLM 免费主力+听悟+Whisper 保底、单步异常不中止整链（#510 重排，链式降级，原 #498/#485/#486）、摘要 NotebookLM chat.ask 免费优先+DeepSeek/gpt API 链回退（api 路径内部 DeepSeek 优先省钱，#532；勾了 china-kritisch 的素材跳过 DeepSeek 直接用 OpenAI，#731）、邮件通知+Signal 通知（signal-cli 关联设备，发 Note to Self，#521，二者独立可选、互不影响；消息抬头播客名·星期·日期、链接在末尾，单集日期按 Europe/Berlin 显示，#532）、摘要 table.media 风格（`<p>` 段落+每段首句 `<b>` 加粗总结，#567）+详情页 Regenerate summary 按钮、邮件主题=`播客名 - 单集标题`（查不到播客名只用标题，不要退回死前缀）+ `summary_zh` 开头中文总结（#708 起是 `summary_de` 的**完整翻译**：同段落数、同顺序、同事实，同样 `<p>`+段首 `<b>`，HSK4-5 用词；提示词里德语先写、中文后译，JSON 里 `summary_de` 排在前面；渲染三处——邮件 `podcast._summary_zh_html`、详情页 `app.js._summaryZhHtml` 均"先全转义再放行 `<p>/<b>/<strong>/<em>/<i>/<br>`"，Signal 用 `_summary_to_plain_text` 剥标签；#708 之前的旧条目是纯文本，两处渲染都按空行补 `<p>`；**是增量不是必需**——成功判定只看 `summary_de`，模型漏掉中文总结不能让整集失败）+ **德语摘要就是纯德语**（#979，撤销 #631 的 `pinyin/汉字` 标注和中文公司名）；已泛化为知识库存储层，见 `knowledge/` 包
├── annotate/              # 知识库生词标注分派（#804）：__init__.py 按 languages 的 annotator 字段分派，zh 走 zh_annotate（原样不动），romance.py 是法语/西语实现（entry_forms 精确匹配，零词干还原）+ stopwords_fr/es.txt 功能词表
├── knowledge/             # 知识库摄取（#650–#655，播客功能泛化，见「知识库」节）：rendition.py（按语言渲染摘要，#804）、youtube.py（字幕摄取）、article.py（正文抽取）、instagram.py（Reel/Post 摄取，yt-dlp 元数据+音频下载，#750）、files.py（上传的 txt/md/pdf/docx 抽文本，#835）、ingest.py（唯一入库管线）、mailbox.py（IMAP 邮件收件）、newsletter.py（已知邮件通讯的发件人注册表+样板清洗，#925）、signal_inbox.py（Signal Note to Self 分享收件，含 text 前缀粘贴正文，#749/#834）
├── books/                 # 书籍阅读器（#836）：epub.py（纯标准库 zipfile+ElementTree）、
│                          #   pdf.py（pypdf，按页抽文字层+记真实页码，不做 OCR）、paginate.py（定长切页）、
│                          #   __init__.py 的 ingest_file() 是唯一入库入口
├── verb_grammar/          # 每种语言的动词语法（#1717）：es/fr + *_patterns + labels；引擎在 verb_slots/conj_patterns
├── verb_slots.py          # 动词时态×人称轮换（#1295，es/fr）：为动词卡挑最少用过的槽位，故事句子必须用该变位形
├── lexicon.py             # 按语言的词形→原形词汇表（#1293）：读 resources/{lang}-lexicon.json.gz（目前只有 es），由 scripts/build_es_lexicon.py 离线生成；缺文件 = 没有词汇表，从不抛异常
├── zh_annotate.py         # 生词标注（#638，零 AI）：HSK 表+词库+jieba+pypinyin+谷歌翻译
├── translator.py          # 翻译：**三条通道依次降级**——谷歌 /m 网页（UA 必须伪装成浏览器，#890）→
│                          #   谷歌 translate_a/single JSON（#1140）→ **自家 DeepSeek**（#1144）
│                          #   🔴 一条通道不够：谷歌拦/限流机房 IP 时全应用的翻译同时静音（词释义/译 按钮/rendition/
│                          #   书页），而每个调用方都优雅降级，从外面看就像应用有 bug。2026-09-14 一天内全灭两次。
│                          #   DeepSeek 那条排最后，是唯一不看别人脸色的（`purpose="translate_fallback"`，一篇约
│                          #   $0.002，进 /api/costs）；AI 关闭/离线/无 key 时跳过；**行数对不上一律判失败**，
│                          #   绝不按位置把译文塞给句子。批量结果是按行切开的，这一条不能松
│                          #   通道成功后记住它（按语言对），失败即忘，**且 30 分钟过期**（#1146）——谷歌答的是 429，
│                          #   限流会过去，永久偏好等于恢复之后还一直付钱
│                          #   答 429/403 的门进 15 分钟冷却，**原因跟着冷却一起记**，否则后面的报错只剩 "skipped"
│                          #   微软 Edge 免密钥那条试过又删了（#1142→#1146）：auth 端点 404，换 UA 也一样，
│                          #   留着只是自检里多一行红字 + 每次多一个白跑的往返。**开不了的门不是后备**
│                          #   `GET /api/translate-selftest` 逐条通道自检，报错里带拦截页标题（诊断就是那一句）
├── tts.py                 # edge-tts 封装（离线模式下只读缓存，#612）
├── app_tz.py              # 进程时区（#1456）：默认 Europe/Berlin，APP_TIMEZONE 可覆盖；database/core.py 导入即生效，不改系统时区
├── routes/dictionary.py   # AI 词典 API（#746）：/api/dict/lookup + 历史；结果存 dict_queries（database/dictionary.py）
├── review_notify.py       # 复习收尾提醒（#701）：去重 + 发信，判定在 database.due_notification_status()
│
│   # ── 本地 / 离线模式（#612、#625）──
├── offline.py             # OFFLINE_MODE / LOCAL_MODE + 联网探测
├── sync_offline.sh        # 同步 sync/pull/push
├── run.local.sh           # 本地模式启动，日常用（#625）
├── run.offline.sh         # 硬离线启动，飞机用（#612）
│
│   # ── 运维与文档 ──
├── requirements.txt       # Python 依赖清单
├── DEPLOY.md              # 服务器从零到上线的部署教程
├── deploy/                # systemd 单元、Caddyfile 示例、deploy.sh（自动部署）
├── scripts/               # morning_pregen.py（早晨预生成故事+TTS）、podcast_check.py（播客爬虫定时脚本）、due_check.py（复习收尾提醒定时脚本，#701）、knowledge_mail_check.py（知识库邮件收件定时脚本，#655）、signal_check.py（知识库 Signal 分享收件定时脚本，#749）、offline_sync_server.py + offline_tts_manifest.py（离线同步，#612）、fsrs_optimize.py（用 review_log 训练个人 FSRS 权重，#629）+ README
├── docs/yaml-format.md    # YAML 词条格式完整文档
├── docs/knowledge-base.md # 知识库功能总体设计（#650–#655 各 Issue 引用的唯一设计说明）
└── data/
    ├── srs.db             # SQLite 数据库（生产版在服务器上！）
    ├── books/             # 上传的 EPUB/PDF 原件（#836，不进离线同步）
    └── tts/               # TTS 音频缓存
```

---

## 生产环境（2026-07-07 上线）

系统运行在一台 Linux VPS 上，Daniel 通过手机/电脑浏览器访问 `https://biangbiangmian3000.danielschreiber.eu`（登录保护；凭据不入库——仓库是公开的）。

**服务器用户（2026-12-13 起，#1730）：** 服务以独立用户 **`biang`** 运行（不能 SSH 登录、没有 sudo，只能 `sudo systemctl restart biangbiangmian3000`），代码在 `/home/biang/biangbiangmian3000`，部署日志 `/home/biang/deploy.log`，cron 全部由 `deploy/crontab.managed` 管理。代理只用 `ssh vps-agentes`（没有 sudo）：能读部署日志、`systemctl status`，读不到 `/home/biang` 里的文件。**生产库只读查询**：`ssh vps-agentes "sudo -n -u biang /usr/local/bin/db-readonly biang 'SELECT …'"`（实时数据，只允许 SELECT 和 `PRAGMA table_info` 之类，一次一条，最多 1000 行）。需要 root 或要动生产库的事，写成脚本让 Daniel 用 `sudo` 运行（规则见 `~/.codex/AGENTS.md`「服务器访问：没有 root」）。不再用 `ssh root@…` / `ssh anki@…`。

### 登录与认证

- **登录是 HTML 表单 + 长期签名 Cookie（#666）**，不是 HTTP Basic Auth：iOS 钥匙串只保存**表单**登录，原生 Basic 弹窗它一律不存也不自动填，Daniel 每次进都要手打密码。`GET/POST /login`（`static/login.html`，两个输入框必须带 `autocomplete="username"` / `current-password`，这正是钥匙串识别的前提）→ 校验通过下发 `anki_session` Cookie（HMAC 签名，含过期时间戳，有效期一年，HttpOnly/SameSite=Lax，HTTPS 下 Secure）。签名密钥由 `AUTH_USERNAME`+`AUTH_PASSWORD` 派生 —— 改密码即自动作废全部旧会话，无需存密钥
- **Basic Auth 保留作回退**（curl/脚本），中间件顺序是 Cookie → Basic → 拒绝
- **未认证时 `/api/*` 必须返回 401 JSON，不能重定向**：给 `fetch()` 一个 200 的 HTML 登录页会让所有前端请求"成功"拿到垃圾。页面路径才 303 跳 `/login`；`app.js` 的 `api()` 收到 401 自动跳登录页
- Caddy 反代后应用自己收到的是明文 HTTP，Cookie 的 `secure` 标志按 `X-Forwarded-Proto` 判断

### 数据库与部署

- **唯一生产数据库在服务器上**（`/home/biang/biangbiangmian3000/data/srs.db`）。本地开发只用 `run.dev.sh` + `data/dev.db`。**本地的 `data/srs.db` 已过时，绝不要把它当作现状或复制回服务器。**
- **自动部署：** 服务器 cron 每分钟运行 `deploy/deploy.sh`——**PR 合并到 main ≈ 1 分钟后自动上线**（拉取、装依赖、重启 systemd 服务 `biangbiangmian3000`）。这行 cron 由 `deploy/crontab.managed` 管理（`deploy.sh` 每轮调用 `install_cron.sh` 同步，#1454）
- **自动备份（#1279）：** 服务器 cron 每 6 小时跑 `scripts/backup_db.sh`（快照 + zstd 压缩 + `scripts/backup_retention.py` 清理：2 天全留 → 14 天每天一份 → 60 天每周一份 → 更早每月永久一份；只认 `srs_<时间>.db[.zst]`，一次性手工备份不碰）。🔴 **这行 cron 由仓库管理**：写在 `deploy/crontab.managed`，`deploy.sh` 每轮调用 `deploy/install_cron.sh` 同步进 crontab——改备份 cron 只改那个文件，不要 `crontab -e`。2026-10 之前它是手工加的一行、从不删除，攒到 37 GB 把磁盘塞到 94%
- HTTPS 由 Caddy 反向代理提供（证书自动续期）；从零搭建教程见 `DEPLOY.md`

### Claude 可以直接 SSH 上服务器

**Claude 有服务器的 SSH 免密访问权限，排查线上问题时直接连上去看，不要让 Daniel 手动跑命令转述结果。**

- **排查线上故障第一步永远是看日志**：`journalctl -u biangbiangmian3000` —— 播客卡死（#565/#566）、早晨预生成失败（#517）这些事故，日志里都写着原因，靠猜要多花几小时
- 常用途径：读 systemd 服务状态与日志、看 cron 是否在跑、确认部署是否真的上线了（`deploy/deploy.sh` 每分钟一轮）、查生产数据库的**只读**问题
- **服务器*系统*时区仍是 `Asia/Shanghai`（UTC+8）**（同服务器有其他项目，所以不改），但**应用进程由 `app_tz.py` 设为 `Europe/Berlin`**（`APP_TIMEZONE` 环境变量可覆盖，#1456）：`database/core.py` 一导入就生效，所以应用和所有 import `database` 的脚本里 `anki_today()`、`datetime.now()` 和 Anki 日分界都按德国时间。早晨预生成已搬进 `deploy/crontab.managed`，按德国时间 06:00（每小时触发、命令内判断，#1456）；其余手工行都是分钟级轮询，不依赖时区。SQLite 的 `datetime('now')`（`generated_at`、`reviewed_at`）是 UTC。诊断"今天有多少卡到期"时要分清是哪个时钟：应用进程 = 德国时间，crontab = 上海时间，SQLite `now` = UTC。**备份文件名 `srs_<时间>` 自 #1463 起是德国时间**（之前是上海时间；两种名字共存期间排序最多差 7 小时，无害）
- 🔴 **生产库上的写操作要先问 Daniel**：`/home/biang/biangbiangmian3000/data/srs.db` 是唯一真库。只读查询（`SELECT`）随便跑；`UPDATE`/`DELETE`/迁移必须先说清楚要改什么、影响多少行，得到同意再动。备份是每 6 小时一次，最坏能丢 6 小时
- **改代码仍然走 PR，不要 SSH 上去直接改文件**：服务器每分钟 `git pull`，手改的文件下一轮就被覆盖，而且改动不进版本库、没人知道（R1/R9 在服务器上同样成立）
- **具体连接方式（主机、用户名、密钥路径）保存在 Claude 的项目记忆中，不写入公开仓库** —— 本仓库是公开的

---

## 笔记本模式：本地 + 离线（议题 #612、#625）

笔记本上跑一份完整的应用，像 Anki 桌面版。**服务器永远是主库**，笔记本是副本。

```bash
bash run.local.sh            # 日常（2026-08-04 起，#625）：有网全功能，断网自动降级
bash run.offline.sh          # 飞机上：硬离线，连探测都不做
# 同步：界面顶栏 ⟳ 按钮，或者命令行
bash sync_offline.sh sync    # 日常：先推后拉，一步到位
bash sync_offline.sh pull    # 只拉不推（放弃本地改动）
bash sync_offline.sh push    # 只推不拉，推完归档本地库
```

两种模式共用 `data/offline.db`，在家同步好直接带上飞机。

### 两种模式的区别

- **`LOCAL_MODE=1`（`run.local.sh`，#625）**：日常实例。有网时 AI 故事、edge-tts 生成、翻译全部可用；断网后自动降级成下面 `OFFLINE_MODE` 的行为，**不用重启**。判断靠 `offline.network_available()`：带缓存的 TCP 探测（在线缓存 60 秒、离线 10 秒，超时 1.5 秒，探测目标 `LOCAL_MODE_PROBE_HOSTS`，默认 DeepSeek + Bing 语音端点——在中国不用 VPN 就能连）
- **`ai_disabled()` 必须是函数不能是常量**：原来 `routes/utils.DISABLE_AI` 是模块级常量，进程启动时就冻死了，本地模式下 Wi-Fi 回来也解不开。改函数时 story/review/podcast 的调用点都要跟着改
- **`OFFLINE_MODE=1`（`run.offline.sh`）**：飞机专用的硬开关，保留不变——需要"绝不发出站连接"的保证，连探测都不做。隐含 `DISABLE_AI`；TTS 只读 `data/tts/` 缓存，未命中抛 `tts.NotCachedOffline` → `/api/tts-file` 返回 404。**关键**：无网时 edge-tts 的 WebSocket 会挂到超时，拖死整个请求，所以缓存未命中必须立刻失败
- 故事沿用同步下来的那一份（`DISABLE_AI` 分支本来就是"有缓存就返回、没有就返回 None"）；Again 单句重生成自动跳过
- `GET /api/mode` → `{offline, local, hard_offline}`；`offline` 是**实时值**，本地模式下前端每 60 秒轮询一次，翻转时重放 `showView(_currentView)` 让 Regenerate 按钮跟着出现/消失
- `PORT` 环境变量（默认 8000）让离线实例跑 8001，不占用 Daniel 浏览器连的端口

### 同步

- **界面一键同步（#625）**：顶栏 ⟳ 按钮 →`POST /api/sync/start[?mode=sync|pull]` 起后台线程跑 `sync_offline.sh`，`GET /api/sync/progress` 逐行回传脚本的中文分步日志，成功后失效队列缓存 + 重读日界点 + 清空探测缓存，前端整页刷新（库文件已经被换掉了）。**这两个路由只在 `LOCAL_MODE`/`OFFLINE_MODE` 下注册**（`main.py`）——服务器上必须根本不存在，误调一次就会用某份笔记本快照覆盖生产
- **合并被拒时要有出路**：无令牌（手工拷贝的库）或令牌已轮换（推过一次了）时 merge 会拒绝，这是对的，但用户会永远卡住。`mode=pull` 是逃生口：只下载、覆盖本地。前端只在日志里出现 `sync token` 时才显示 ⤓ 按钮，并用 `showConfirm` 明说未同步的复习会丢失
- **同步只合并 `cards` + `review_log` 两张表**（`scripts/offline_sync_server.py`，纯标准库，通过 ssh stdin 管道执行，不依赖服务器已部署该版本）。离线期间服务器 cron 仍在写入（播客单集、预生成故事、成本日志），整库对拷会毁掉这些数据——**绝不整库覆盖**
- **同步令牌**（`app_settings.offline_sync_token`）：`pull` 时写入服务器并随快照带走，`push` 时两边必须一致，合并后轮换 → 同一份离线库无法重复 push；手工拷贝的库没有令牌，直接拒绝
- **冲突按 `cards.last_review` 谁晚谁赢**（#625）：原来笔记本无条件覆盖服务器，飞机上没问题，但本地模式变日常后，手机上复习完再一同步就静默丢进度。`review_log` 两边的记录始终都保留，所以调度输了的那次复习仍然进统计
- **下载先落 `.incoming` 再 `mv` 就位**（#625）：应用可能正开着这个库，`scp` 直接覆盖会让它好几秒读到写了一半的文件；rename 是原子的。换库后还要删掉可能残留的 `-wal`/`-shm`/`-journal`，旧日志套新库会直接损坏数据
- **传输量优化**（实测链路 ~2.7 MB/s，整个 pull 十几秒；这两项优化仍然保留，只是并非为了救命）：
  - 快照**瘦身**：`prepare` 在快照上（不动生产库）清空 `api_call_log`、`podcast_episodes.transcript_*`、`stories.prompt_text` 再 VACUUM → 29.6 MB 降到 18.5 MB。`prepare … --full` 可保留全部
  - 音频**按需**：`scripts/offline_tts_manifest.py` 从拉下来的库算出真正会用到的语音（故事句子 `sentence_zh` + 到期词 `word_zh`，前端只请求这两种），再与服务器实际存在的文件取交集 → 一百多个文件 / 几 MB，而不是整个 118 MB 的 `data/tts/`。**必须取交集**，否则 rsync 会为缺失文件返回非零码，`set -e` 会中断整个脚本

### 改这些脚本时的坑

- **中文提示里紧跟变量必须写 `${VAR}`**：`"…下载到 $LOCAL_DB（约 7 MB）"` 会让 bash 把全角括号的字节也算进变量名，配合 `set -u` 直接退出（#619）。这个仓库的脚本提示全是中文，极易踩
- **脚本改动必须实机跑一遍，`bash -n` 不够**：它只查语法，`set -u` 的 unbound variable、选项不被支持（#617）都要到运行时才暴露。离线同步脚本用 `ANKI_REMOTE_DIR=/tmp/xxx`（服务器上的副本靶子）+ `ANKI_LOCAL_DB=/tmp/yyy.db`（临时本地库）就能安全演练，**两个都要设**——只设前者会给真的 `data/offline.db` 盖上演练令牌，之后它再也推不回生产库了
- **rsync 只能用两边都支持的选项**：脚本跑在 Daniel 的 macOS 上，系统自带的是 **openrsync**，不认 GNU 的 `--info=progress2`（#617 因此挂掉）。用 `--progress`。凡是只在服务器上验证过的命令，都要想一想 Mac 上是不是同一个实现
- 测试见 `tests/test_offline_sync.py`

---

## 启动、CLI 与环境变量

```bash
bash run.sh          # 生产启动（读取 .env，清理 8000 端口）——服务器上由 systemd 代替
bash run.dev.sh      # 开发启动（DB_PATH=data/dev.db，DISABLE_AI=1）
bash run.local.sh    # 本地模式启动（LOCAL_MODE=1，端口 8001）——见"笔记本模式"
bash run.offline.sh  # 硬离线启动（OFFLINE_MODE=1，DB_PATH=data/offline.db，端口 8001）——见"笔记本模式"
python main.py import                # 导入 imports/ 下的 YAML（目录需存在）
python main.py status [--deck X]     # 显示每个牌组/类别的到期数量
```

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `ANTHROPIC_API_KEY` | 必填 | Claude API 密钥 |
| `DEEPSEEK_API_KEY` / `ZHIPU_API_KEY` / `QWEN_API_KEY` | 可选 | 其他 AI 提供商密钥 |
| `OPENAI_API_KEY` | 默认 AI 功能需要 | 全应用默认 `gpt-6-luna`；briefing 管线可用 `BRIEFING_MODEL` 覆盖，自动回退顺序为 `gpt-6-luna` → `gpt-5.6-luna` → `gpt-5-mini`。旧模型仍可手动选择，历史价格记录保留 |
| `DB_PATH` | `data/srs.db` | 数据库路径（开发用 `data/dev.db`） |
| `DISABLE_AI` | `0` | 设为 `1` 跳过 AI 故事生成 |
| `OFFLINE_MODE` | `0` | 设为 `1` 进入硬离线模式（#612）：隐含 `DISABLE_AI`，TTS 只读缓存，零网络请求，连探测都不做 |
| `LOCAL_MODE` | `0` | 设为 `1` 进入本地模式（#625）：有网全功能，断网自动降级为离线行为 |
| `LOCAL_MODE_PROBE_HOSTS` | `api.deepseek.com,speech.platform.bing.com` | 本地模式判断有没有网时探测的主机（443 端口，任一连通即算在线） |
| `ANKI_LOCAL_DB` | `data/offline.db` | 同步脚本的本地库路径；配合 `ANKI_REMOTE_DIR` 做演练时必须一起设 |
| `PORT` | `8000` | 服务监听端口（`run.offline.sh` 用 8001） |
| `APP_TIMEZONE` | `Europe/Berlin` | 应用进程时区（#1456）；空值 = 用系统时区 |
| `LOG_LEVEL` | `INFO` | 日志级别（`DEBUG` 输出详细日志） |
| `DEV_CLEAR_DB` | `` | 设为任意值启动时清空数据库——生产环境绝不要设置 |
| `AUTH_USERNAME` / `AUTH_PASSWORD` | 可选 | 两者都设置时启用登录保护（保护所有路径，`/login` 除外）。主流程是 HTML 表单登录 + 一年期签名 Cookie（#666），Basic Auth 保留作 curl/脚本的回退 |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_USERNAME` / `SMTP_PASSWORD` / `SMTP_FROM` | 可选 | 播客爬虫（#479）邮件通知用；`SMTP_PORT` 默认 587（STARTTLS）；未配置时跳过发信，记日志，不算失败 |
| `SPOTIFY_CLIENT_ID` / `SPOTIFY_CLIENT_SECRET` | 可选 | 播客爬虫用 Spotify Web API 搜索单集链接；未配置时退化为 Spotify 搜索链接 |
| `PUBLIC_BASE_URL` | `https://biangbiangmian3000.danielschreiber.eu` | 播客邮件/Signal 通知里转录页链接的域名前缀 |
| `SIGNAL_ACCOUNT` / `SIGNAL_CLI_PATH` | 可选 | 播客爬虫（#521）Signal 通知用，**以及**知识库 Signal 分享入口（#749）的收件用；`SIGNAL_ACCOUNT` 是 Daniel 关联设备所属号码（如 `+49…`），`SIGNAL_CLI_PATH` 默认 `signal-cli`；`SIGNAL_ACCOUNT` 未配置时发送/收件都跳过，记日志，不算失败。一次性 signal-cli 安装/扫码关联步骤见 `scripts/README.md`（两个用途共用同一次关联，不用配两遍） |
| `ALIBABA_CLOUD_ACCESS_KEY_ID` / `ALIBABA_CLOUD_ACCESS_KEY_SECRET` | 可选 | 播客爬虫（#498）通义听悟（转录主力）用的阿里云 AccessKey；未配置时自动跳过，落到 Whisper/NotebookLM |
| `TINGWU_APP_KEY` | 可选 | 播客爬虫（#498）通义听悟控制台创建的应用 AppKey；与上面两个 AccessKey 变量任一缺失都会跳过听悟。一次性开通步骤见 `scripts/README.md` |
| `KNOWLEDGE_IMAP_HOST` / `KNOWLEDGE_IMAP_PORT` | 可选 | 知识库邮件收件（#655）的 IMAP 服务器；端口默认 `993`（SSL） |
| `KNOWLEDGE_IMAP_USER` / `KNOWLEDGE_IMAP_PASSWORD` | 可选 | 知识库邮件收件（#655）专用邮箱的登录凭据；三者（含上面两个变量）任一未配置时 `scripts/knowledge_mail_check.py` 直接跳过，不连接 |
| `KNOWLEDGE_MAIL_ALLOWED_SENDERS` | 已废弃 | #960 起自动处理哪些发件人由库里的 `mail_senders.auto_process` 开关决定（📬 Mailbox 里逐个发件人点开），不再读这个变量。设了也没有任何作用 |
| `GROQ_API_KEY` | 可选 | Instagram Reel 转录（#750）的主力，Groq `whisper-large-v3-turbo`（约比 OpenAI 便宜 9 倍、快 10 倍）；未配置时自动回退已有的 OpenAI `whisper-1`（`OPENAI_API_KEY`），只是单价贵约 9 倍——不是本功能能否使用的前提。获取方式见 `scripts/README.md` |
| `INSTAGRAM_COOKIES_FILE` | `data/instagram_cookies.txt` | Instagram Reel 摄取（#750）用的登录态 cookies（Netscape 格式，`yt-dlp --cookies`）；文件不存在时公开 Reel 仍会尝试下载，不一定成功。会过期，过期时的错误信息会明说，一次性导出步骤见 `scripts/README.md` |
| `YT_DLP_PATH` | `yt-dlp` | Instagram Reel 摄取（#750）用的 yt-dlp 可执行文件路径；系统级命令行工具（同 `ffmpeg` 的处理方式），装在非默认位置时指过去 |
| `YOUTUBE_COOKIES_FILE` | `data/youtube_cookies.txt` | 有声书摄取（#1054）从 YouTube 下载音频用的登录态 cookies（Netscape 格式，同 `INSTAGRAM_COOKIES_FILE`）。**服务器的机房 IP 被 YouTube 拦**（2026-09-05 实测：`Sign in to confirm you're not a bot`，即字幕 API 那个 `RequestBlocked` 在下载侧的同一件事），没有 cookies 基本下不动；文件不存在时仍会尝试，失败信息会明说可能缺 cookies 或已过期。导出步骤见 `scripts/README.md` |
| `WHISPER_CPP_PATH` | `whisper-cli` | 听读模式本地转录（#1053）用的 whisper.cpp 可执行文件；系统级工具（同 `ffmpeg`/`yt-dlp`），未安装时该路径自动跳过并报可读原因。一次性编译步骤见 `scripts/README.md` |
| `WHISPER_CPP_MODEL` | `/opt/whisper.cpp/models/ggml-large-v3-q5_0.bin` | 同上，量化模型文件路径 |
| `WHISPER_CPP_MODEL_FAST` | `…/ggml-base.bin` | 文本锚定对齐（#1051/#1074）专用的小模型：那条路上 ASR **只提供时间轴**，文字会被已有的正确转录整个替换掉，所以模型糙一点完全没关系，换来的是快十倍以上。文件不存在时回落默认模型并 warning |
| `AUDIO_ASR_PROVIDER` | 按凭据自动选 | `openai`（`whisper-1`，$0.36/小时）或 `groq`（`whisper-large-v3-turbo`，$0.04/小时）。不设时：有 `OPENAI_API_KEY` 就用它，否则用 Groq，都没有才报错。有声书自 #1090 起默认走云端——本地 whisper.cpp 在这台机器上比实时慢 4–6 倍，不实用 |

注意：uvicorn 直接启动不建表——测试前先手动 `database.init_db()`（`run.sh`/`main.py` 会自动处理）。

---

## 数据库模式（概述）

```
deck_presets → decks（自引用 parent_id，支持嵌套）→ entries
                                                      ├── entry_examples
                                                      ├── entry_measure_words（量词）
                                                      ├── entry_conjugations（动词变位，时态×人称，#596）
                                                      ├── entry_relations（同义词等关系）
                                                      ├── entry_components（sentence 类型的组成词）
                                                      ├── entry_characters → characters → character_compounds
                                                      └── cards → review_log

decks → stories → story_sentences → entries（外键）
```

- **entries.note_type：** `vocabulary` | `sentence` | `chengyu` | `expression` | `grammar`
- **entries 主要字段：** `definition`（英）、`definition_zh`（中）、`definition_de`（德）、`notes`、`source_sentence`、`grammar_notes`、`register`
- `cards.due` 是单一 TEXT 字段：学习/重学状态为 ISO 日期时间，复习状态为 ISO 日期
- `cards.state`：`new` | `learning` | `review` | `relearn` | `suspended`
- `cards` 的 FSRS 字段：`stability`、`difficulty`、`last_review`；另有 `step_index`（学习步骤位置）、`lapses`、`learning_again_count`、`is_leech`
- `stories` 没有唯一约束——同一（日期、类别、牌组）可有多条记录；最新 `generated_at` 为活跃故事，永不自动删除
- `story_sentences` 按位置将故事与词汇 1:1 关联

---

## 调度算法 —— FSRS-5（默认）+ SM-2 回退

复习阶段的调度自 2026-06（PR #343）起使用 **FSRS-5**（`fsrs.py`，DSR 记忆模型：Difficulty/Stability/Retrievability）。`enable_fsrs=0` 时回退到旧 SM-2（`srs.py` 的 `calc_review`）。FSRS 的难度向均值回归，消除了 SM-2 的"ease 地狱"。

> 🔴 **改任何调度参数前先跑 `SELECT preset_id, COUNT(*) FROM decks GROUP BY 1`。** Daniel 全部牌组都绑在 `deck_presets` 的 **id=2（"Anki Default"）**，preset 1（"Default"）上一张卡都没有。2026-07-15 那次调优改的是 preset 1，等于什么都没做，白白浪费三周才发现（#629）。

**生产实测参数（2026-08-08，#629）：** 内置默认权重对 Daniel 系统性乐观——实测遗忘率 `creating` 31%、`listening` 21%，且遗忘率随间隔的曲线是**平的**（1-3 天就忘 20.7%）。平坦曲线 = 整体校准偏差，不是长期衰退；连 1-3 天都记不住说明卡片毕业时根本没学扎实。已把 preset 2 改为 `desired_retention=0.95`、`learning_steps='1m 10m 1d 3d'`、`relearning_steps='10m 1d'`，并写入用 `scripts/fsrs_optimize.py` 训练出的个人权重（验证集 log loss +3.0%）。想重训直接跑该脚本（默认只读，`--write` 才写库）。

### 按类别的调度预设（#1372）

`category_presets(lang, category, preset_id)` 把（语言, 类别）绑定到一个预设：有绑定时，该语言该类别的卡一律用它调度（`get_card`、`get_preset_for_deck(d, cat)`、`_get_presets_bulk(ids, cat)`、统计里的 learned_interval/步骤），**不改写 `decks.preset_id`**——SQL 统一用 `database.effective_preset_id_sql()`。没有绑定 = 原行为，中文默认无绑定（preset 2 不动）。
- 类别胶囊的 ⚙ 打开**类别模式**：只显示调度字段，换预设只改绑定（`GET/PUT /api/category-preset`），保存走 `PUT /api/presets/{id}`；「Language default」= 解绑。
- 牌组 ⚙ 是**牌组模式**：只有显示顺序、埋藏、启用类别、类别顺序、音频，没有调度。
- 启用/停用类别的开关不受绑定影响（`_CATEGORY_DISABLED_SQL` 仍读牌组自己的 preset）。被绑定的预设不能删。
- #1736：根牌组的新卡上限只作用于与根牌组同语言的叶子（All = 中文）；非中文语言没有绑定时，语言级总上限取语言预设（⚙ 显示的那个，含类别覆盖）。中文不变。

### 状态机
`new` → `learning`（学习步骤）→ `review`（毕业）；`review` 评 Again → `relearn` → 完成步骤后回 `review`。

### 学习/重学阶段（步骤制；默认 learning_steps=`1 10` 分钟，relearning_steps=`10`）
- **Again** → 回 step 0
- **Hard** → `learning_hard_1d` 开关（默认开）：任意步一律延迟 `learning_hard_days`（默认 1 天，可为小数）——让半记住的卡明天再现；开关关闭时用 Anki 经典行为（步骤均值/×1.5）
- **Good** → 推进一步；最后一步 → 毕业
- **Easy** → 立即毕业
- **1 天按钮碰撞（#1242）**：学习/重学时若 Hard 与原本的 Good 都显示 1 天，且 Easy 至少 3 天，Good 提前毕业，落在 Hard（1 天）到 Easy 毕业天数之间的百分比位置：每个预设可配 `learning_good_compromise_pct`（默认 35%，#1376，偏向 Hard），`good = round(1 + (easy-1)·pct/100)`，夹在 2 天与 easy-1 天之间；预设开关 `learning_good_compromise` 关闭则完全不碰（Good 照旧）。例如 `1d / 1d / 13d` 变为 `1d / 5d / 13d`；实际随机浮动后的 Good 仍至少 2 天，且短于 Easy 的基础天数。其他步骤照旧。
- **短期记忆（#470）**：FSRS 开启时，步骤阶段每次作答都更新 S/D——新卡第一次作答即播种，之后 Again ×0.50 / Hard ×0.84 / 推进步骤的 Good ×1.41（短期公式 w17/w18）；毕业间隔与按钮预览因此随作答历史自适应（先 Again 再 Good ≈ 1 天，纯 Good 仍 ≈ 3 天）

### 毕业间隔
FSRS 用毕业评分播种初始 stability/difficulty：默认权重下 **Good ≈ 3 天，Easy ≈ 16 天**（`fsrs.init_stability`）。FSRS 关闭时用预设的 `graduating_interval`（1）/ `easy_interval`（4）。

### 复习阶段（FSRS）
- 每次复习按已过天数计算可提取性 R，更新 S/D；下次间隔 = R 衰减到 `desired_retention`（默认 0.9）所需的天数
- **Again** = 遗忘：lapses+1，温和降低 stability，进入 relearn 步骤
- 间隔上限 `maximum_interval`（默认 36500）；预览确定性显示、提交时才加 Anki 风格随机模糊（fuzz）；强制 Again<Hard≤Good<Easy 单调
- **Shift+S** 打开调度检查器面板（当前卡的 S/D/R 与每个按钮的结果）

### 难词（leech）
- 复习态：lapses ≥ `leech_threshold`（默认 3）→ 暂停并标记 `is_leech`
- 学习态：Again 次数 ≥ `learning_leech_threshold`（默认 6）→ 同上
- **Shift+L** 复习时手动标记难词

---

## 队列设计

`routes/queue_manager.py` 实现 Anki v3 风格的持久会话队列（SessionQueue/QueueManager）：
- 每个 Anki 日（德国时间凌晨 4 点为界，设置页 Day boundary）首次访问时构建一次，之后在内存中维护
- **主队列**：预先交错排列的卡片 ID（日内学习 + 复习 + 新建混合）；**日内学习队列**：按时间戳排序，每次取卡前检查
- 失效条件：Anki 日期变更、撤销、队列耗尽、删除/埋藏卡片；缓存键 `(mode, deck_id_or_ids, category)`
- `POST /api/review` 返回 `{next_card, counts}`——无需额外请求
- **有故事时的排序一律走 `database.story_sort_key()`，不许再写 `story_pos.get(word_id, <最大值>)`（#732）**：故事只覆盖**生成那一刻到期**的词，所以复习到一半加词再重新生成，早上剩下的卡（尤其按了 Again 的）必然被甩出新故事。原来三处排序都把它们赋成 9999 / `len(sentences)` / `inf`，于是排在**所有新卡之后**——新卡多的日子永远轮不到，而牌组角标照常显示，看起来就像卡片丢了。没有故事时走的是 learning-first（Anki 默认），这条保障在有故事时必须同样成立。分三组：① 不在故事里的**非新卡**（到期欠账，且没有句子可读）→ ② 故事内按叙事顺序 → ③ 不在故事里的**新卡**（生成之后才加进来或提升的词）
- **重新生成故事会覆盖当时全部到期的卡**，剩下没做完的卡因此和新词一起拿到新句子；生成之后才到期的卡（例如随后按了 Again）沿用旧句子，由 `_attach_again_sentence` 单独重生成

---

### 自定义队列混合（#1694）

`deck_presets.queue_mix`（JSON 或 NULL）：`{"learning":[s,e],"review":[s,e],"new":[s,e]}`，单位是本次会话的百分比（0 = 开头，100 = 结尾）。**NULL = 原行为**（learning 优先 #920 + `new_review_order`/`interday_learning_review_order`），一个字节不变。设了之后这两个下拉框失效，由它决定顺序。
- 分组：learning = 学习/重学步骤 + 间隔低于 `learned_interval` 的复习卡；review = 已学会；new = 新卡。第 i 张（共 n 张）目标位置 = `s + (e-s)·(i+0.5)/n`，按目标位置合并（`database.apply_queue_mix()`），组内顺序不变；有故事时组内按故事位置（`remix_with_story()`）
- 卡片带 `_mix_ordered`/`_mix_group`/`_mix_spec` 标记；`QueueManager._build` 看到它时，已到期的学习卡留在主队列的混合位置（同 #462 的故事模式），之后才到期的（Again 后）照旧插队
- 多牌组/unified 会话取**第一个叶子牌组**的预设（根牌组 All 被所有语言共用，不能用它）。`get_due_cards_any_cat()` 收集后先剥掉逐叶子 `get_due_cards()` 留下的 `_mix_*` 标记（#1708）：叶子预设不同时一半卡带标记、一半不带，曾让 All 的故事计数 500、直接退回 Words only
- 写入走 `normalize_queue_mix()`（非法 → `ValueError` → 400，先校验再写）；读取走 `parse_queue_mix()`（坏数据 = 关闭，不抛异常）
- 界面：牌组 ⚙ 的「Custom queue mix」（开关 + 三行起止 + 预览条 + Evenly mixed）。**主页语言行（🇪🇸 Español 等）的 ⚙（#1696）**打开同一个弹窗的「只有队列混合」模式（`data-opt-mode="queuemix"`），走 `GET/PUT /api/lang-queue-mix?lang=`，写进该语言所有未删除牌组用到的每个预设（`database.set_lang_queue_mix()`，先校验再写），弹窗里列出受影响的预设名。**#1711 起同一个弹窗还有 Categories 三块开关（读/听/创）**：`PUT` body 可带 `switches`；中文写进中文牌组用到的全部预设，其他语言只写语言预设（`database.lang_switch_preset_ids()`，同首页读取规则 #898，绝不写西语牌组绑定的共享预设）；body 不含 `queue_mix` 时不动队列混合。
- **类别覆盖（#1698）**：类别胶囊 ⚙（类别模式）有 Use language setting / Off / Custom 三态，存 `app_settings.queue_mix_cat`（`{"es:listening": {mix}|"off"}`，不写预设——没有 #1372 绑定时各类别共用一个预设）。**规则：从哪里开始复习就用哪里的设置**——单类别会话（`get_due_cards`/`get_due_cards_multi`）走 `database.resolve_queue_mix(preset, lang, category)`：覆盖优先，`off` = 原顺序，没有覆盖 = 继承预设；全类别会话（`get_due_cards_any_cat`，内部 `_cat_override=False`）只看预设。multi 解析为 None 时要剥掉逐牌组调用留下的 `_mix_*` 标记。测试见 `tests/test_queue_mix.py`

### 按类别的新卡顺序（#1713）

类别胶囊 ⚙（类别模式）的「New card order (this category)」：Use deck setting（原行为）/ Newest added first / Oldest added first / Random。存 `app_settings.new_order_cat`（`{"zh:creating": "newest"}`），`GET/PUT /api/category-new-order?lang=&category=`。
- 「加入时间」= 卡片 id；`random` 用 `sha1(今天:id)`，同一天稳定（队列重建不会换掉故事里的新卡）
- `database.reorder_new_cards(cards, langs_of)` 只在各组自己的位置里重排新卡，**在所有新卡上限之前**调用：`get_due_cards`（叶子内）、`get_due_cards_multi`、`get_due_cards_any_cat`（跨叶子）——所以它决定的是「今天进队列的是哪一批新卡」。原来的 gather order 只在叶子内部排，跨牌组做不到「全部新卡里最新的先来」
- 只改新卡之间的顺序，新卡/学习/复习的混合（queue mix、new/review order）不变；全类别会话（All、语言行）同样生效——这是选卡，不是会话混合（与 #1698 的「从哪开始用哪的设置」不冲突）
- 测试 `tests/test_new_order_cat.py`

### 按类别一键重置为新卡（#1715）

**界面按钮已于 2026-12-15 按 Daniel 要求移除**，后端接口保留。原为类别 ⚙ 底部「Reset to new…」：把某语言某类别所有 learning/review/relearn 卡重置为新卡（字段同 `reset_word_to_new`，牌组不变，due=今天，`review_log` 保留）。**不动** suspended（手动、leech、各种闸门）和 `Saved` 牌组。`GET /api/category-reset` 预览张数，`POST` body `{expected:N}` 与当前张数不一致 → 409，什么都不写。不可撤销，所以前端先显示张数再 `confirm()`。测试 `tests/test_category_reset.py`

## 同词多卡同天到期：谁保留（按语言设置）

一个词（或西/法语动词 + 它的形态卡，#1553）有几张卡同一天到期时，只有一张留在当天，其它被埋到明天。原来固定是 listening → reading → creating（creating 总被挤走）；现在由 `database/sibling_priority.py` 决定，**默认所有语言 Creating → Listening → Reading**（Daniel 2026-12-14），设置页 Review →「Card priority per word」可按语言改（`app_settings.sibling_priority`，`{"zh": "creating,listening,reading"}`；`GET/PUT /api/sibling-priority`，PUT body `{lang, order:[…]}`，非法 400）。
- 排序键 `sibling_rank()`：① learning/relearn 永远优先（学习步骤里的卡不被挤走）② 语言的类别顺序 ③ review 先于 new ④ 卡片 id。**类别顺序压过 review/new**：新的 creating 卡也会挤走到期的 listening 复习卡
- 用到的地方：`_get_virtually_buried_word_ids`（故事词表）、`count_due_deduped`（父牌组角标）、`get_due_cards_any_cat` 里的 `_drop_outranked_siblings`（All/语言行混合会话只给赢的那张；只丢赢家预设真会埋的状态，保留 #1395 不规则动词例外）、`daily_target` 的可用估计
- 单类别会话（点 L/R/C 胶囊）不变：先复习哪张就埋其它的。别把它和牌组的 `category_order`（会话内显示顺序）混为一谈
- 测试 `tests/test_sibling_priority.py`

## 多语言支持

同一个软件、同一个数据库里学习多种语言（2026-07-06 起，议题 #428–#431）。当前：中文（zh，默认）+ 法语（fr，CEFR B1）+ 西班牙语（es，CEFR A2）——两种罗曼语的释义都以德语为主。

> **不分库是有意的决定（#803）**：知识库、`review_log`、统计、离线同步全部跨语言共享，分库要靠 `ATTACH`，`database/` 里每条查询都得改。语言隔离靠 `lang` 列 + `languages.py` 的语言族配置。

- **`languages.py` 是语言注册表**：每种语言定义 TTS 语音、翻译源、分词方式（jieba/空格）、AI 提示词参数、牌组树根名（`deck_root`，#726）、功能开关（拼音/汉字/量词仅中文）。加新语言 = 加一个条目
- **`decks.lang` / `entries.lang`**（默认 `'zh'`）：目标语言；子牌组创建时继承父牌组的 lang
- `word_zh` 对所有语言存"目标语言词形"（`_zh` 后缀是历史遗留）；法语词条的 pinyin/characters 留空
- **等级共用 1–6 整数**（#596）：`entries.hsk_level` 对中文存 HSK 1–6，对法语存 CEFR（A1=1 … C2=6，YAML 里写 `level: "B1"`）；故事设置弹窗的背景词汇难度滑块两种语言通用（1–6），前端按 `languages.py` 的 `level_system` 显示 "HSK 3" 或 "B1"，法语故事提示词用滑块值生成 "CEFR A1-X" 上限（原来写死 A1-A2）
- **动词变位**（#596）：`entry_conjugations` 表按"时态 × 人称"通用存储（person='' 表示分词等无人称形式，position 保留 YAML 顺序）；法语 YAML 用 `conjugations:` 映射导入；`/api/word/{id}` 返回 `conjugations`，词条详情页和复习卡背面渲染 Conjugation 折叠区（每时态一张小卡片）；同义反义词/相似句处理对法语也启用
- **词条按语言唯一**（#803）：`UNIQUE(word_zh, lang)`。原来是全局唯一，加西班牙语必撞车——法语和西语共享大量同形词（`capital`/`animal`/`total`），全局唯一会把新西语词静默认成已有的法语词条
- **语言族（#803）：** `languages.py` 里 `_SINITIC_BASE` / `_ROMANCE_BASE` 两个基底 dict，各语言用 `{**_ROMANCE_BASE, ...}` 继承再覆盖差异（`features` 必须显式合并，否则子语言会整块顶掉基底的开关）。中文是自成一族；法语、西班牙语同族，以后加葡语/意语就是再加一个条目。每种语言带 `family` / `annotator` / `features.conjugation|gender|inflection`
- **形态表 `entry_forms`（#803）：** 统一存动词变位和名词/形容词词形，取代只有"时态 × 人称"的 `entry_conjugations`（该表保留但代码不再读写，**唯一事实来源是 `entry_forms`**）。`kind='conjugation'` 时 `paradigm`=时态、`slot`=人称；`kind='inflection'` 时 `paradigm`=维度（`nombre`/`genre`）、`slot`=值（`pluriel`/`féminin`）。`idx_entry_forms_form` 是必需的：知识库标注靠 `database.forms_lookup(词形, lang)` 判断"这个词形属不属于我学过的词"，每篇文章要查几百次——**罗曼语的生词判定不做词干还原，全靠这张表**，所以加词时必须把全部变位/词形都生成出来
- **`entries.gender`（#803）：** 名词的阴阳性（`m`/`f`/`mf`），中文恒为 NULL
- **`entries.etymology`（#906）：词源取代罗曼语的 Word Analysis**：法语词没有汉字可拆，那个区块只剩一行重复词头。现在 `lang != 'zh'` 时复习卡右栏与词条详情页**不渲染** Word Analysis，改渲染 Etymology（德语散文，`renderEtymologySection()`）。中文侧一个字节不变——中文的词源在 `characters.etymology`，是**按字**的，两者不是一回事，所以列名分开、AI 字段名也分开（`entry_etymology` vs `etymology`），否则 `routes/browse.py` 里每个分支都会变成二义的
  - fr/es 的加词提示词输出**顶层 `etymology:` 块标量**，不再往 `note` 里塞 `**Étymologie:**` 行——藏在散文里的东西没法单独渲染，也没法单独重新生成
  - ↺ 走 `ai.generate_entry_etymology()`（纯文本提问，不是 JSON）：`regenerate_entry_fields()` 是**中文词典**提示词，它的 "etymology" 指的是字级的，拿它去问 `parler` 的汉字组成纯属烧钱。模型返回空 → 抛 `ValueError`，不拿空白盖掉好答案
  - **复习卡的行记录（`database/cards.py`）不 SELECT `etymology`**，所以复习中打开编辑框时该字段取自 `wordDetails`；两处都没有就整个字段隐藏、保存时也不发送——空文本框存回去会静默清空词源
- **`known_words` 按语言（#803）：** 主键改为 `(word_zh, lang)`；`database` 里的四个函数都加了 `lang` 参数（默认 `zh`，中文调用点行为不变）
- **总体设计见 `docs/multilang.md`** —— 为什么不分库、语言族模型、各阶段接口约定都在那里
- **中文专属：** 汉字分解、量词、拼音、kahneman/paste/contextsummary 故事模式
- **主页语言标签页**（#436）：`GET /api/langs` 返回使用中的语言；前端多于一种语言才显示标签栏，选择存 `localStorage`。所有主页/复习/故事/统计接口支持可选 `?lang=`（默认不过滤，向后兼容）；解析规则统一为 `lang 参数 或 get_deck_lang(deck_id)`
- **故事按语言隔离：** `stories.lang`（NULL = 中文旧数据）；聚合牌组（如 All）在各语言标签下维护独立的活跃故事；后台生成的 progress_key 含 lang

---

## 数据与导入

**数据库是唯一事实来源。** 原来的 `imports/` YAML 目录已于 2026-07-07 删除——所有历史词条都已在数据库里，生产数据库在服务器上。

导入机制本身仍然存在（`importer.py`、`POST /api/import`、`python main.py import`，读取 `imports/<Source>/*.yaml`）：需要批量导入新词汇时，重新创建该目录放入 YAML 即可。日常添加单个词条：界面顶栏 `＋` 按钮（见下），或 `de-zh-bot` 技能生成 YAML 后导入。

- **YAML 格式完整文档：** `docs/yaml-format.md`（中文格式：词性/例句/词源/汉字分解；法语格式：`lang: fr` + `type: word|sentence`，经 `importer._normalize_fr_entry` 适配后复用全部下游逻辑）
- 文件顶部可选 `lang:` 字段（默认 `zh`）决定导入到哪个语言的牌组
- AI 在故事提示词（tíshící - prompt）中被告知"非目标词汇只使用 HSK 1–2 的词汇"
- 汉字分解、量词、同义反义词、语法结构、`word_analyses` 组件处理**仅中文**执行

### 界面内添加生词（#627、#636、#643、#715、#726）

顶栏 `＋` → 输入词 → 回车或点"加" → 后台 DeepSeek 生成完整词条 → 进 **★ List**（`Saved` 牌组，挂起，不进任何复习队列）。

> **界面上只有 ★ List 这一个去处（#715，Daniel 2026-08-12 决定）**：顶栏 ＋、知识库详情页的生词表格、`/add` 页面三处的 Today/Tomorrow 按钮全部撤掉，一律 `day='list'`。新词先攒着，之后在 Browse 的 saved 视图主动提升（那个「→ Add to Daily」按钮**保留**——★ List 是暂存区，总得有出口）。**后端 `day` 参数照旧支持 `today|tomorrow|list`**：Daniel 已有的 iOS 快捷指令 `/add?word=X&day=today` 不该突然改行为，而且以后想恢复某个按钮只是加回一个按钮。`/add` 因此仍尊重 URL 里的 `day`，只是无参数时默认 `list`。

**复用导入器，不写特例建卡代码：**

- `ai.generate_word_entry_yaml()` 把 `de-zh-bot` 技能的中文词条规则移植成服务端提示词，输出 **YAML** 而不是 JSON —— 这样能直接交给 `importer.import_yaml_content()`，例句/量词/同义反义词/汉字分解/词源全部复用既有下游逻辑，**没有一行特例建卡代码**。这也意味着卡片与手工导入的词条完全一致（`importer._create_cards` 的 due 就是 `anki_today()`，`_make_leaf_decks` 建的子牌组名与 `get_or_create_category_decks` 相同）
- 模型没返回 YAML 列表项时抛 `ValueError`；导入数为 0 的"完成"任务前端也报错 —— **绝不把垃圾内容悄悄写进库，也不假装成功**
- 生成约 30 秒，所以走后台线程 + `job_id` 轮询（复用 `_import_jobs` 机制）
- 只接受中文输入：德/英输入需要 AI 反问是哪个意思（`de-zh-bot` 就是这么做的），一个无交互的输入框做不到，猜错会静默存进一个错词
- **不阻塞连续输入**（#636）：提交后立刻清空输入框，每个词进弹窗里的队列各自轮询自己的 job

**已有的词：移动，不是新增**

- `cards` 有 `UNIQUE(word_id, category)`，一个词终身只有三张卡，`insert_card` 对它是静默无效果的 —— 不存在"再加一张到今天"。已有词**不调 AI**（重新生成的内容会被 importer 当重复丢掉，纯烧钱）
- **再次添加已学过的词 = 重置为新卡**（#675，Daniel 2026-08-10 明确要求，此前是拒绝并返回 `already_exists`）：`database.reset_word_to_new(word_id, leaf_decks, due, from_deck_id=None)` 把该词的三张卡搬进今天/明天的 Daily 叶子牌组并清空全部调度状态。`promote_saved_word` 现在只是它 `from_deck_id=Saved` 的一层薄封装
  - **这是不可撤销的破坏性操作**：stability/difficulty/interval/lapses 是这个词的全部 FSRS 记忆模型。所以接口返回 `status="reset"` + `previous_decks` + `reviews_discarded`，前端如实显示"↺ reset from X → Y, N reviews discarded"，**不报一句平淡的成功**。卡片原本只在 `Saved`（没有进度可丢）时返回 `status="promoted"`，措辞不同
  - `review_log` 的历史记录不删，所以统计不受影响

**三个去处：★ List / 今天 / 明天**

- **★ List**（#677）：`day="list"` —— 照常花钱生成完整词条，但卡片直接进 `Saved` 牌组并挂起，**不进任何复习队列**，直到在 Browse 的 saved 视图点 "→ Add to Daily" 提升。`database.stage_word_in_saved()` 是 `promote_saved_word` 的逆操作
  - **导入仍走今天的 Daily 牌组，之后再搬**：直接以 `Saved` 为父牌组导入会建出 `Saved::listening` 等叶子牌组，而 Browse 的 saved 过滤器认的是 `deck_name === 'Saved'`
  - **挂起靠 `state`，不靠 `due`**：`cards.due` 是 `NOT NULL DEFAULT date('now')`，写 NULL 直接违反约束。停留在 `Saved` 的卡照样有 due 值，是 `state='suspended'` 把它挡在队列外
  - 停放**不清空** FSRS 字段（挂起已经够了；真要激活时 `promote_saved_word` 会重置），所以 `reviews_discarded` 返回 0 —— 与上面的 `reset` 不同，这不是破坏性操作
  - Browse 的 saved 行只在词条**没有释义**时才显示 "✨ Generate"，★ List 进来的词内容已齐全，再生成纯烧钱
- **今天/明天（#636，#715 起界面不再提供，接口保留）**：`day` 参数同时决定 Daily 牌组、`promote_saved_word` 的 due 和 `importer.import_yaml_content(due_offset_days=)`。**牌组和 due 必须一起后移** —— 未来日期的 Daily 牌组被 `parse_daily_deck_date` 锁住不可复习，卡片若还 due 今天就永远够不到

**单一入口与独立页面**

- **`/api/add-word-ai` 是全应用唯一的加词入口**（#643）：顶栏 ＋、播客单集的 HSK 生词表格、复习界面长按词的菜单、以及 `/add` 页面，全部共用 `shared.js` 的 `addWordViaAi()`。原来播客/长按走的 `/api/quick-add-word` 已删除 —— 它只让 AI 填四个字段（无例句/汉字分解/量词/同义反义词），而且 `added_to_deck` 分支在词已学过时被 `INSERT OR IGNORE` + `UNIQUE(word_id, category)` 全部静默丢弃，却照样返回成功。**加词只能有一条管线**，否则修好的坑会在第二条路上重新出现
- **独立加词页 `/add`（#668）+ URL 参数（#686）**：可收藏的网址，打开就是输入框（存 iPhone 主屏当图标用）。`?word=生态`（或 `?w=`）+ 可选 `&day=today|tomorrow|list` → 打开即自动提交，供 iOS 快捷指令在任意 App 里一键加词；`day` 非法值回落 today（词才是重点，不该为此失败）。**提交后必须 `history.replaceState` 抹掉参数** —— 否则刷新或 iOS 恢复标签页会静默再花一次 AI 钱。`static/add.html` 是自包含页面，**故意不加载 `app.js`** —— 5.5 KB vs 完整应用的 77 KB + 491 KB JS，秒开就是这个功能的全部意义。为此把 `addWordViaAi()` 和 `api()` 从 `app.js` 抽到 `static/shared.js` 两页共用，**不复制第二份**（理由同上条；`tests/test_add_word.py` 有一条测试专门守着 `app.js` 里不能再出现这两个定义）

**加西班牙语词与罗曼语形态（#805）**：`lang` 支持 `zh|fr|es`

- **加词必须把全部变位/词形生成出来**，这不是锦上添花：知识库判定"这个词形我学过没有"靠的是 `entry_forms` 的精确匹配（`database.forms_lookup()`，零词干还原），漏掉的变位就等于这个词在阅读里永远显示为生词。提示词对法语/西语强制要求：动词给完整变位表、名词给 `gender:` + 复数、形容词给阴性/复数
- **词头一律是词典形，输入的变位形自动还原（#924）**：Daniel 是从阅读里挑词的，敲进来的多半是 `mangeons`/`réduites`/`chats`。fr/es 的加词提示词和 `/dict` 提示词都有 `DICTIONARY FORM` 段：动词还原成不定式、名词单数、形容词阳性单数（`expression`/`sentence` 和真正词汇化的分词是例外），输入的那个形式写进 `note` 说明，不当词头。否则整棵 `entry_forms` 会围着一个变位形展开，上一条的精确匹配就全落空
  - **输入变位形先查库再决定花不花钱**：`database.get_word_by_form(词形, lang)`（`entries.word_zh` ∪ `entry_forms.form`，同样零词干还原）命中就走既有的"已存在的词"分支，`/api/add-word-ai` 和 `/api/save-word` 都查。原来 `get_word_by_zh("mangeons")` 查不到 → 二次付费生成 + 第二个词头，`UNIQUE(word_zh, lang)` 因为拼写不同拦不住
  - **导入回来的词头可能和输入的不是同一个字符串**，所以 `importer` 的返回值带 `imported_words`，`day='list'` 的入 Saved 和任务汇报都用它——用 Daniel 敲的字符串去 `get_word_by_zh()` 会找不到，卡片静默留在 Daily 牌组里
- YAML 里 `conjugations:` 进 `entry_forms(kind='conjugation')`，`forms:`（`{维度: {槽位: 形式}}`）进 `kind='inflection'`，`gender:` 进 `entries.gender`。格式见 `docs/yaml-format.md`
- **词典 `/dict` 支持 fr/es**（`ai.DICTIONARY_PROMPT_ROMANCE`，移植自 `de-fr-bot`）：**返回的 JSON 契约与中文版完全一致**，所以前端渲染代码不分语言。★ 加词仍然走 `/api/add-word-ai`——词典不得成为第二条加词管线（#643）
- **`GET /api/langs?available=1` 返回全部已注册语言**，`/add` 和 `/dict` 用它；主页标签栏仍用"在用语言"。区别是有意的：**一门新语言还没有牌组，按"在用"过滤就永远加不了它的第一个词**

**加法语词（#726）**：`lang` 参数（`zh` 默认 / `fr`）同时决定提示词和牌组树

- **每种语言一棵平行的牌组树**，根名在 `languages.py` 的 `deck_root`（zh → `Daily`，fr → `Français`）：`Français::<日期> · Listening/…` + `Français::Saved`，牌组本身 `lang='fr'`。**必须如此**——全应用的语言过滤（`_lang_subquery_clause`、`get_descendant_leaf_deck_ids`）筛的是 `decks.lang` 而不是 `entries.lang`，法语卡放进中文牌组会在 fr 标签下消失、反而混进中文复习队列（生产库里 #726 之前导入的那 7 个法语词正是这个状态）
- `Français::Saved` 的**牌组名仍是 `Saved`**（路径末段），所以 Browse 的 saved 视图（认 `deck_name === 'Saved'`）一行都不用改
- **已有词按请求语言查（#1450）**：词条按 `(word_zh, lang)` 唯一，同形词在不同语言是不同词条；不带语言查询会把西语 `venir` 认成法语词并把法语卡搬进 Saved。`promote_saved` 仍按该词条自己的语言落点
- **按语言校验输入文字体系**（zh 必须含汉字；fr 不能含汉字且要有拉丁字母）：加词框没有反问的机会（`de-zh-bot`/`de-fr-bot` 技能是靠追问"你指哪个意思"的），把德语词喂给法语提示词会静默生成一个错词条。查文字体系分不出法语和德语，但至少挡住 `生态` 走法语提示词
- 法语输出**自带 `lang: fr` 头**，不靠目标牌组的语言推断——条目格式（`word:`/`level:`/`examples[].fr`）和 lang 必须一致，写在文档里能整类消灭"法语词条被当中文导入"
- 复习界面长按菜单的两个按钮（`+ Add to Daily`、`★ Save for later`）按**当前卡片的语言**走（`currentCardLang()`），跟主页在哪个标签无关——词是从这张卡里挑出来的
- `/add` 支持 `?lang=fr`（每种语言一个 iOS 快捷指令）；页面自己拉一次 `/api/langs` 决定是否显示语言切换钮，**不加载 `app.js`** 的原则不变

---

## ★ List 中文词频排序（#1246）

Browse 的中文 ★ List 新增 `Frequency: most common first`，整词排名越小越靠前，未收录词排最后；每行显示排名或 unlisted。离开中文 Saved 视图恢复默认排序。西班牙语（#1386）同样有这个排序，排名取 `resources/es-lexicon.json.gz` 的原形频率。`word_frequency.py` 缓存读取 `resources/subtlex-ch-ranks.json`（SUBTLEX-CH，99,121 词，电影字幕语料）；`database/browse.py` 按词条语言返回 `frequency_rank`，非中文返回 null。无数据库迁移，无运行时下载。来源和重建方式见 `resources/README.md`。

## 法语与西语同等支持（#1717）

法语有了西语的全部动词功能：时态×人称轮换、变位模式卡（✓/✗ 第二评分）、不规则动词形态卡、信号词+LLM 德语译文、变位表、词汇表、词频、CEFR 提示阶段、每日补充（默认关）、带冠词的名词。下面各「西班牙语……」节描述的机制**对法语同样成立**，除非写明只有西语；设计与加新语言的步骤见 `docs/multilang.md`「动词语法」。

- **结构**：引擎 `verb_slots.py` / `conj_patterns.py` / `irregular_cards.py` 与语言无关；语法在 `verb_grammar/{es,fr}.py` + `*_patterns.py`，时态名在 `verb_grammar/labels.py`（两种语言不得同名）。🔴 包外不许再写 `lang == "es"` 来回答语法问题，用 `verb_grammar.has/get(lang)`
- **今日时态（#1434/#1438）只有西语有**（Daniel 2026-12-10：法语先不要），形态卡的引入闸门因此对法语不存在
- API 是 `/api/{lang}/conj-settings|conj-patterns|verb-slot-weights|irregular-form-cards`（无语法的语言 404）；`/api/es/tense-focus` 只有 es。设置键 `es_*` 不变，法语为 `fr_*`。设置页 Spanish / French 共用 `_verbLangPanelsHtml(lang)`
- 测试 `tests/test_fr_verbs.py`

## 西班牙语词汇表：词形→原形（#1293）

之前罗曼语阅读器完全不认原形：点 `fui` 会把变位形原样丢给谷歌翻译，没存过的变位形全算"生词"，加词时发的也是变位形。现在仓库自带一份西班牙语词汇表 `resources/es-lexicon.json.gz`（词形→原形、动词时态/人称、频率排名、名词性别、英文释义、德语释义），做法同 #1246：静态资源，运行时零网络、零 AI。来源（doozan/spanish_data 的频率表和维基词典；#1305 起变位与德语释义来自 kaikki.org 的 Wiktionary 抽取，取代原来只有 637 个动词的 Jehle 表）、许可和校验和见 `resources/README.md`；由 `scripts/build_es_lexicon.py` 离线生成，不在运行时构建。

- **Wiktionary 构建（#1305）**：变位取 en.wiktionary 的完整变位表（只收词频表里的动词；voseo、带代词的组合形式不收，`-se` 式虚拟式过去时和阴性/复数分词只进 `forms` 不打标签——`form_for()` 取文件里第一个形式，一个槽位只能有一个带标签的形式）。德语释义 `lemmas[*].de`：de.wiktionary 西语词条的译词优先（跳过 form-of 义项，否则会冒出「3. Person Singular … des Verbs contar」），不够再用德语词条里的西语译词反查、按出现次数排序。`annotate/romance.py` 对能唯一还原原形且有 `gloss_de` 的词直接用它，**只把其余的词送谷歌翻译**
- **`lexicon.py`（仓库根目录）按语言通用**：只要 `resources/{lang}-lexicon.json.gz` 存在，该语言就"有词汇表"。API：`available` / `lemmas_of(form, lang)` / `lemma_info` / `verb_tags` / `grammar_label`（如 `ser/ir · Indefinido · 1. Sg.`）。**所有函数都不抛异常**：文件缺失（仅 debug 日志）或损坏（warning）都退化成空词汇表
- **`annotate/romance.py` 的"已认识"判定多了一层**：原有的词形精确匹配不变，另外把每个词的全部候选原形拿去查 `forms_lookup` / `known_words` / 基线词表 / 功能词表，**任一原形已认识就算已认识**。多义词形（`fui` → ser/ir）同理，不猜是哪一个。新词和 `mode=all` 两条路共用同一个 `_word_dicts()`，所以字段一致
- **词条字典新增字段**：`lemma`（候选原形唯一时是原形，否则仍是词形）、`lemmas`（全部候选）、`grammar`、`definition`（英文释义兜底）。`word` 永远是词形——前端靠它定位点击。德语释义对唯一原形去翻译，多义/未知词形仍翻词形
- **★ List 和 ✓ Known 发的是 `lemma`**（`_addWordFromDict` / `_markKnownFromDict`），点 `hablamos` 加进去的是 `hablar`。`routes/knowledge.py` 的 `_with_entry_ids` 在词形查不到条目时再按原形查一次
- **西班牙语 A1 基线词表（#1294）**：Daniel 的分级测试结果是扎实的 A1，所以 `annotate/baseline_es.txt` 把词频排名前 300 的原形（排除专有名词）当作"已认识"。默认故意取紧：分级测试里排名 336 的 `ayer`、438 的 `lograr` 他仍不认识，给太宽会把真正的生词藏起来。这是**近似**：真正的 A1 表应是 ELELex（CEFRLex 西语），但构建环境下载不到。只存原形不存变位形——#1293 之后罗曼语标注器按原形判定。重建：`python scripts/build_es_baseline.py [--top 300]`
- **名词带冠词显示（#1294）**：测试里出现过 "la clima" 这类性别错误，所以西语名词词头在复习卡背面和词条详情页显示为 "el clima" / "la cuenta"。`languages.article_for(word, gender, lang)` 按 `languages.py` 里的 `articles` 表取冠词；以 stressed a/ha 开头的阴性名词（`agua`、`águila`、`alma`、`arma`……，显式词表）单数用 `el`；`mf` 给 `el/la`；不抛异常。法语同样支持（#1717，元音/哑音 h 前省音为 `l'`）。`GET /api/word/{id}` 多返回 `article` 字段，**只用于显示**：存库的 `word_zh` 仍是裸词，编辑框也不带冠词。
- **全部词模式包含功能词（#1311）**：`_annotate_all()` 不再跳过 `stopwords_*.txt`（`era` 是 ser 的 Imperfecto，正是要查的词），这些词带 `function_word: true`；听力提示 `_hintKeepWord()` 对它们恒保持可见，与之前一致。Creating 卡背答案句 `#correct-answer-text` 同样 `_makeWordsTappable()`。
- **法语自 #1717 起有自己的 `fr-lexicon.json.gz`**（`scripts/build_fr_lexicon.py`），走同一条路；没有词汇表文件的语言 `lemma == word`

## 西班牙语动词：时态×人称轮换（#1295）

中文里"认识一个词 = 会用它"；西语里认识 `ir` ≠ 会说 `fui`。分级测试：现在时没问题，过去时完全没有。而故事提示词原来要求目标词"必须以给定形式出现"，动词因此永远是不定式，变位从没练过。

- **不加新卡**：动词仍是三张卡。每次为动词卡生成故事句子时，选一个（时态, 人称）槽位，要求句子**恰好**用那个变位形。卡片上显示小标签（如 `Indefinido · 3. Sg.`），因为德语 "ich spielte" 对应 jugué/jugaba 有歧义
- **槽位选法（#1306 起加权）**（`verb_slots.assign_slots()`）：选 `(已用次数+1)/权重` 最小的槽位（次数跨所有西语动词），所以长期占比≈权重占比；并列 → 权重大的 → 最久没用的（从没用过算最久）→ 随机；权重 0 = 永不选。槽位权重 = 时态权重 × 人称权重，**形态卡（#1296，时态固定）只用人称权重**。同一篇故事内每选一次就给本地计数 +1，所以一篇故事会铺开到不同槽位。**历史就是 `story_sentences.verb_slot` 列**（`database.verb_slot_usage(lang)` 聚合），不建新表
- **默认权重**在 `languages.py` 的 `es["verb_slots"]`（`tense_weights` / `person_weights`，百分比）：时态 ind_pres 62 / ind_pret 14 / ind_impf 8 / subj_pres 7 / ind_fut 5 / perf 4 / subj_impf 1.3；人称 3s 47 / 1s 22.5 / 2s 12 / 3p 11 / 1p 7 / 2p 0.4。来源：doozan/spanish_data 的 frequency.csv（OpenSubtitles）按 es-lexicon 标签汇总。配置里没有权重的时态按 1（`ind_cond` 按 3）
- **命令式有自己的人称权重（#1605）**：`imp_aff`/`imp_neg` 没有 yo，`3s`/`3p` 是 usted/ustedes，通用权重（3s = él，47）会让 usted 占 61%。`es["verb_slots"]["imperative_person_weights"]`（tú 55 / usted 20 / nosotros 15 / ustedes 10 / vosotros 0）按通用权重在命令式人称上的总和归一化，所以命令式整体份额不变。唯一入口 `verb_slots.person_weight(pw, tense, person)`：普通轮换、形态卡、今日时态、`conj_patterns.pick_person` 都走它，别处不许再直接读 `pw[person]` 当槽位权重；设置页暂不可改
- **设置页可改权重**：设置页 Spanish 块的 "Verb slot weights"，覆盖值存 `app_settings.es_verb_slot_weights`（JSON `{"tenses":{},"persons":{}}`），`verb_slots.weights(lang)` = 默认值叠加覆盖值（只认已知代码、值须为 0–1000 的有限数；存的数据损坏就忽略并回落默认）；`GET/PUT/DELETE /api/es/verb-slot-weights`（PUT 校验失败 400，DELETE = 恢复默认）
- **启用哪些时态在 `languages.py` 的 `es["verb_slots"]`**：现在是全部七个：Presente → Indefinido → Imperfecto → Perfecto → Futuro → Subjuntivo presente → Subjuntivo imperfecto。法语见 #1717
- **Perfecto 是组合出来的**（`perf` 不是词汇表里的时态码）：`haber` 现在时对应人称 + 过去分词（`ha hablado`）。覆盖词汇表里约 2,900 个动词（#1305 起来自 Wiktionary 变位表）；没有该形式的槽位自动跳过
- **Presente progresivo（#1606）**：`prog` 同样是组合时态：estar 现在时对应人称 + 副动词（`estoy hablando`，自反 `me estoy quejando`），权重 4，是 `es.verb_slots.tenses` 的第 11 个时态。不建形态卡、不进变位模式调度器（`conj_patterns.TENSES` 不含它，所以没有 ✓/✗ 变位评分）；已存的今日时态设置不会自动加入它，要在设置页勾选
- **多词动词短语（#1508）**：`tener prisa`、`irle bien a alguien`、`darse cuenta de algo` 由 `expressions.expression_forms()` 生成表层形：动词按词汇表变位 + 其余词原样；占位词（alguien/algo/qn/qch）连同前面的介词去掉；附着代词挪到动词前（`le va bien`，反身 `se` → me/te/se/nos/os）。并入 `database.surface_forms()`，故事匹配、复习高亮/填空、知识模式都认得 `tengo prisa`。批次里有这类短语时故事提示词多一条规则，否则逐字不变。法语同样支持（#1717）
- **自反动词已支持**（#1301，`quejarse` 等）：`target_form()` 把代词放到变位形前面（`me quejé`、`me he quejado`）；形态卡（#1296）不收自反动词
- **匹配规则**：句子含目标形式（词边界、不分大小写）→ 记下 `verb_slot`/`grammar_hint`；AI 写了别的形式但仍能匹配（不定式、`surface_forms`）→ 卡片照收、**不挂标签**（标签会撒谎）。补漏句（`_patch_missing`）同样无槽位
- **`database.surface_forms()` 对非中文并入 `lexicon.forms_of()`**：AI 生成的 `entry_forms` 不全时，高亮/填空/知识模式匹配照样认得变位形。西语反身动词也并入造句槽位的 `target_form()`，例如 `acostarse` 在重组题中会遮住 `se acosta`（#1647）
- **只在 story/qa/expository 三个模式生效**（`ai.generate_story` 的非中文分支）；知识模式和 Again 单句重生成不变，因此那些句子没有标签
- 复习句高亮（#1643）：非中文卡复用填空的词形匹配，按词边界忽略大小写，保留原句文字并高亮完整词形（如 `Cualquiera`、`aportara`）。
- 前端：`static/app.js` 的 `_renderGrammarHint()` 填正面 `#grammar-hint` 和背面 `#grammar-hint-back`（只用 `textContent`），每张卡都重置；测试见 `tests/test_verb_slots.py`

## 西班牙语不规则动词形态卡（#1296）

**#1539 起（Daniel 2026-11-14 定）**：每个**不规则动词 × 它含不规则形式的时态**一张卡（如 `traer · Indefinido`），卡内**只在不规则的人称之间轮换**（`traer · Presente` 永远是 traigo）。时态 `verb_slots.IRREGULAR_CARD_TENSES` = Presente、Indefinido、Imperfecto、Futuro、Imperativo（肯定）、Participio、Gerundio；**不含 Subjuntivo、Condicional**；Perfecto 不单独建卡，由 Participio 代表。例：traer → Presente/Indefinido；resolver → Presente/Imperativo/Participio；subir、buscar → 无。
- **Imperativo 形态卡只问 tú（#1706，Daniel 2026-12-05 定）**：usted/nosotros/ustedes 就是 Presente de subjuntivo（已有自己的卡），vosotros 几乎不用。`verb_slots._CARD_PERSONS` + `card_irregular_persons()`：只有 tú 形不规则（ten、haz、piensa、resuelve）的动词才建 Imperativo 卡，旧卡也只轮 tú。变位表红点、`tense_is_irregular` 仍用完整的 `irregular_persons()`；否定命令式（imp_neg）不受影响。存量卡由 `database.retire_tu_regular_imperative_cards()` 在 `init_db()` 里一次性清理（标记 `retired_tu_regular_imperative_cards`，tú 规则的 Imperativo 卡软删除，复习历史保留）#1438 的「25 动词 × 全部时态」和 `form_card_candidates()` 已删除。

- 🔴 **不规则 = 按发音与规则构词不同，纯拼写变化不算**（`verb_slots._phon()` 音位键：c/qu/z、g/gu/j、i/y、重音都归一）：busqué、cojo、venzo、leyó、traído、trayendo 都是规则的。`irregular_persons()` / `irregular_form_tenses()` / `irregular_tenses()` / `verb_regularity()`（reg./irreg. 标签）/ `form_is_irregular()`（变位表红点，#1537）共用这一个定义——**不许再写第二份比较**。🔴 **reg./irreg. 标签在读路径 `GET /api/word/{id}` 里现算，不存库**：普通动词词条按 `word_zh`，形态卡（`note_type='grammar'`）按 `form_lemma`（#1630，之前形态卡恰好没有标签）；新建的动词/形态卡因此自动带标签，无需迁移
- **形态卡与动词互为兄弟卡（#1553）**：`database/siblings.py` 是唯一的分组函数（`sibling_group_key/map/members`）：西语形态卡 → 原形，原形词条 → 同组，其余（中文/法语/别的西语词）= 自己的 word_id。复习后埋藏（`bury_siblings`）、队列/故事的兄弟卡抑制（`_get_virtually_buried_word_ids`）、撤销快照（`get_sibling_cards`）、父牌组角标去重、每日补充都按组算，所以同一动词一天只出一张。#1395 的例外（reading/listening 不埋**同一词条**的 creating）不变，形态卡从不例外。未改：`apply_sibling_repulsion`（到期日错开）仍按 word_id
- **有形态卡的动词默认隐藏普通 creating 卡（#1552）**：设置页 Spanish「Normale Creating-Karte bei unregelmäßigen Verben zeigen」（`conj_patterns.KEY_VOCAB_VISIBLE` = `es_irregular_vocab_creating_visible`，缺省 = 关 = 隐藏）。`database.sync_irregular_vocab_pause(hide)` 用挂起 + 标记（`es_irregular_vocab_paused`，同 #1438 的做法）实现，只动 new/learning/review/relearn 且不在 Saved 的卡，打开开关按 `pre_suspend_state` 恢复；reading/listening 不动；没有形态卡的动词（amanecer、反身动词）不受影响。同步点：`ensure_daily_targets`、`_sync_form_pause_and_invalidate`、`PUT /api/es/conj-settings`；每日补充不会选这些卡
- **加新动词自动建卡**：`routes/imports._generate_and_import_word()` 对 es 调 `irregular_cards.create_cards_for_verb()`，卡片照抄该动词 creating 卡的牌组和到期日；**加到 ★ List 时不建**（#1639：★ List 里一个词只占一行，不被 `servir · Presente` 这类行塞满），从 ★ List 提升到 Daily 时（`/api/saved/{id}/promote`、`/api/words/{id}/to-day`，共用 `_bring_form_cards()`）才创建，并把仍挂在 Saved 里的旧形态卡一起提升
- **一次性迁移**：`scripts/migrate_irregular_form_cards.py`（默认 dry-run，`--write` 才写，幂等）。同动词同时态的旧卡原样保留（FSRS 进度不丢），旧 Perfecto 改名为 Participio，其余旧卡**软删除**（`deleted_at`——`review_log` 是 ON DELETE CASCADE，硬删会丢复习历史），缺的新卡取该动词旧形态卡里最早的到期日和牌组，没有旧卡则取它 creating 卡的
- **Imperativo/Participio/Gerundio 不受「今日时态」引入闸门管**（`sync_form_card_pause` 只管 `FORM_CARD_ALL_TENSES`）：它们不在时态轮换里，被闸门挡住就永远放不出来

- **表示法，无 schema 变更**：普通 `entries` 行，`lang='es'`、`note_type='grammar'`、`word_zh='lemma · 时态标签'`（标签取 `lexicon._TENSE_LABELS`）、`definition_de`=动词德语释义（#1444）、`notes`=德语规律说明、`pos='Verbform'`；只有一张 `creating` 卡
- **显示时词头和时态分开（#1569）**：`form_card_view()` 额外给出 `form_lemma` / `form_tense` / `form_tense_options`；卡背和词条页词头只显示原形，时态作为左上角小标签（`#word-form-tag`）；编辑框里时态是单独的下拉框，保存时前端重新拼成 `lemma · 时态`。**存储的 `word_zh` 不变**（`UNIQUE(word_zh, lang)` 下原形词条与各时态卡必须是不同的键）。编辑框字段名按语言：非中文时第一栏叫 Spanish/French，Pinyin/Traditional/Chinese definition 隐藏
- **不规则性由数据推出，不手写清单**：词汇表形式 vs. 规则构词（见上面 #1539 的发音规则）；旧卡（规则时态、Subjuntivo、Condicional）`parse_form_card` 仍认得，只是迁移后已软删除
- **人称轮换复用 `assign_slots()`**：词头能被 `parse_form_card()` 解析成形态卡时，时态固定、只在六个人称里按"全局最少用、并列取最久没用"挑；`es["verb_slots"]` 启用的时态配置对形态卡不起作用。规则动词完全不变
- `database.surface_forms()` 对形态卡返回该时态的六个形式，复习里的高亮/填空因此可用
- **规律说明是启发式的**（`verb_slots.pattern_note()`）：强 Indefinido、yo-go、e→ie/o→ue/e→i、不规则 Futuro 词干、否则列出不同的人称；末尾 "Wie: …" 列同类动词。`verb_slots.form_card_candidates()` 确定性地给出全部候选
- **设置页按钮** → `POST /api/es/irregular-form-cards` → `seed_es_irregular_form_cards()`：#1539 起只跑迁移计划里的 **create** 部分（给收藏里所有动词补缺的形态卡，从不删除/改名），零 AI、幂等；body `{"activate": true}`（#1438）仍会把 Saved 里的形态卡提升到今天
- 🔴 形态卡 `definition_de` 存真释义（#1444）；生产库的旧行仍存变位表，所以读路径 `database.form_card_view()` 负责替换（存的值等于变位表或为空时，取同语言原形词条的释义，否则词汇表 `gloss_de`；手改过的不动）并给出 `conjugation_row`，背面和详情页单独一行显示；正面提示走 `formCardHint()`（#1569 起是完整德语释义，不再只取第一个义项；空格里显示德语），新增读路径要显示释义时同样要过这个函数
- 形态卡详情由 `database.form_card_detail()` 沿用同语言动词词条的词源、例句、变位表（#1446），只填形态卡自己为空的字段，不写库；动词没有词条时要先走加词管线建词条
- **形态卡主句不显示 `¿Conjugación correcta?`**：该行在形态卡上是重复的；结果由评分推出（Again = 错，其余 = 对），前端 `_derivedConjOk()` 照常带 `conj_ok` + `sentence_id` 上报，所以仍进入 Muster 排程。普通词卡不变
- **Condicional（#1504）**：`ind_cond` 是今日时态轮换的第 8 个时态（`languages.py` 的 `tenses` 末尾）（#1539 起形态卡不再含 Condicional）
- **Imperativo（#1540）**：`imp_aff` 是 `es.verb_slots.tenses` 的第 9 个时态，权重 8（OpenSubtitles：明确的命令式形式约占限定式 5%，歧义形式平分进去约 15%）。**规则动词也按权重轮到**；没有 yo，3s/3p 是 usted/ustedes（标签 `Imperativo · usted`）。反身动词用词汇表的后附形（`quéjate`，不是 `te quéjate`）。`lexicon.form_for` 对命令式取**最短**形式：Wiktionary 把带后附代词的变体（`estate`/`dese`/`mantente`）也标成同一槽位且排在前面。模式卡：`reg:imp_aff:ar|er_ir` + `irr:imp_aff:short_tu`（ten/haz/di）/ `stem`（piensa）/ `subj`（tenga/busque）。不在 `FORM_CARD_ALL_TENSES`（今日时态闸门不管它），但 #1539 起是形态卡时态（`IRREGULAR_CARD_TENSES`）；已存的今日时态设置不会自动加入它，要在设置页勾选
- **Imperativo negativo（#1580）**：`imp_neg` 是 `es.verb_slots.tenses` 的第 10 个时态，权重 2。目标形 = `no` + 词汇表的 imp_neg 形（即 Subjuntivo presente，`no hables`），反身代词放在 no 与动词之间（`no te quejes`），没有 yo；带宾语代词的多词短语跳过。模式卡与 Subjuntivo presente 共用（`pattern_for` 把 imp_neg 映射为 subj_pres，`catalog` 不列它）；不建形态卡。已存的今日时态设置不会自动加入它，要在设置页勾选
- 测试见 `tests/test_irregular_forms.py`、`tests/form_card_conj_derive.test.cjs`

## 带空位的结构（#1674）

- **词头约定**：各部分用 ` ... `（三个半角点，两侧空格；`…` 也接受）隔开，如 `tanto ... como`、`ni ... ni`、`ne ... pas`、`no solo ... sino también`，类型是 `expression`。中文 `由...组成` 沿用原有分支，不走新模块
- **`gapped.py`**（非中文）：`parts()` / `part_forms()`（单词部分并入词汇表变形，tanto → tanta/tantos/tantas）/ `match_span()` / `matches()`。规则：各部分按顺序、词边界、不分大小写；每部分取最早出现；两部分之间的空隙必须含至少一个字母/数字（`tanto como` 不算）且不超过 `MAX_GAP_CHARS=80` 字符。永不抛异常
- **接入点**：`ai.generate_story` 内的 `_word_in_sentence` 与 `ai._word_match`（知识模式）遇到带空位的词头直接走 `gapped.matches`；`database.surface_forms()` 把每个部分的变形并进去（高亮/填空用）
- **提示词**：有带空位的非中文卡时多一条 `_GAP_RULE`（单语言和 🌐 多语言都有；没有时提示词逐字不变）；fr/es 加词提示词多一段 GAPPED STRUCTURES，要求词头写成 `tanto ... como`、例句填满空位
- **前端**：`static/js/review.js` 的 `_targetParts()` 按 `...`/`…` 拆分并 trim，四处原来的 `split('...')` 都改用它；`resolveTargetSurfaces` 对多部分的非中文目标，每个部分只用与它前三个字母相同的变形，免得 `tanto` 去匹配 `como`
- 测试见 `tests/test_gapped.py`

## 西语变位表与区块初始状态（#1356）

- **快捷键 `j`**（`conjugation`，scope shared，复习卡背面 + 词条页）切换 Conjugation 区块；没有该区块（中文词）时什么都不做
- **区块初始状态可设**：`static/app.js` 的 `SECTION_DEFAULTS`（examples closed / notes peek / analysis open / **conjugation open（本议题起）** / inflection closed；`analysis` = Word Analysis 与 Etymology 共用）。用户覆盖存 `localStorage.sectionDefaults`（合并到默认值上，未知键/非法值忽略）；设置页 Review 标签「Section defaults」。五个区块都用 `_sectionInit()` 渲染，全部支持 open/peek/closed 三态
- **#1395 起变位表不再显示生成次数**（原来数的是**生成过的句子**，重新生成一次就再算一次、规则时态还把所有动词混在一起，Daniel 觉得「不可能对」）。每个人称格改为一个小圆点：该形式所属**模式卡**在「产出（Bilden）」下的状态，tooltip 里两种 mode 都有。`practice_counts` / `conjugation_stats` / `practice_count` 已删除
- **规则性推导**（`verb_slots.tense_is_irregular`）：ind_pres/pret/impf/fut 用 `irregular_tenses()`；`ind_cond` 跟 `ind_fut`，`subj_pres` 跟 `ind_pres`，`subj_impf` 跟 `ind_pret`；`perf` 看词汇表过去分词是否异于规则 -ado/-ido；反身动词按原形
- **Imperativo 与 Imperfecto de subjuntivo 读时补全（#1547）**：生产库的西语动词表（AI 生成）只有 9 个时态。`conj_table.complete_conjugations()` 在 `database.get_word_full()` / `form_card_detail()` 里从词汇表补上缺的这两个时态（不写库，已有的时态不重复）：Imperfecto de subjuntivo 只给 -ra 形，插在 Presente de subjuntivo 之后；Imperativo（tú/usted/nosotros/vosotros/ustedes）紧随其后。反身动词与 `-lo` 等宾语代词按重音规则后附（despiértate、vámonos、idos、divertíos、hágalo），多词短语只变第一个词（ten éxito、date cuenta de），ser/estar + 形容词复数一致（estemos orgullosos）。前端把 5 行的命令式放进两栏网格，yo 格留空。测试 `tests/test_conj_table.py`
- **AI 写的时态/人称标签映射**：`tense_code_for_label()` / `person_code_for_label()`（归一化去重音；Participio/Gerundio/Imperativo/复合时态返回 None）

## 西语变位模式卡：第二个评分 + 独立调度器（#1395）

Daniel 2026-11-02 定的：有变位槽位的动词卡复习时打**两个分**——词义（Again/Hard/Good/Easy，照旧）+ 变位（✓/✗；#1566 起**默认已选 ✓**，只有错了才需要按 ✗——再按一次 ✗ 回到 ✓）。变位分数进一个**独立调度器**，调度的是**变位模式**不是动词：错了，同一模式过几天**换一个动词**再来。

- **模式卡不在 `cards` 表里**（`conj_patterns` + `conj_review_log`，`database/conj.py`）：它们从不单独复习，只作为动词卡的附属评分出现；放进 `cards` 会污染队列、角标、统计
- **每个具体变位形唯一归属一张模式卡**（`conj_patterns.pattern_for(lemma, tense, person)`）：规则形 → `reg:{时态}:{词尾类}`（词尾相同的类合并）；不规则组 → `irr:{时态}:{组}`（yo_go、yo_zco、e_ie/o_ue/e_i/u_ue、strong_u/i/j、stem_3rd、y_3rd、ortho、stem、yo_stem、participle…）；ser/ir/estar/haber/dar/ver 和分不进组的形 → `verb:{动词}:{时态}`（ser/ir 的 Indefinido 与虚拟式过去时共用 `verb:ser_ir:…`）。**同一动词同一时态可以属于不同卡**：tengo（yo_go）/ tienes（e_ie）/ tenemos（规则 -er）
- 🔴 **识别与产出分开调度**：每张模式卡两份 FSRS 状态，`recog`（reading + listening 卡）和 `prod`（creating 卡）。**听读答对绝不影响产出的间隔**——产出才是重点，识别好不代表会自己变
- **同一天多次评分**：一个模式一天可能出现在好几句里。当天第一次评分才改状态；之后 ✓ 只记日志，✗ 从当天快照（`day_before`）重算一次失败（每天最多一次）
- **故事选槽位**（`verb_slots.assign_slots`）：① 到期模式优先（按卡片类别的 mode，最过期的先，每篇故事每个到期模式最多一次）；② 新模式，按槽位权重从高到低引入（**#1401 起没有全局每日上限**，`es_conj_new_per_day` 已删除）；③ 否则原来的加权轮换，限定在已引入的模式里
- **Folgesätze（跟进句）已移除（#1536）**：`story_sentences.followup_word_id` 列保留，旧行始终被 `followup_word_id IS NULL` 过滤，绝不成为卡片主句；库里的 `es_conj_prod_per_verb`/`es_conj_followups_per_day`/`es_conj_intro_series` 键不再读取。
- **到期模式没有合适的动词 → 提前拉取**（`conj_patterns.ensure_pullforward`，挂在 `ensure_daily_targets` 里）：把一张已学会（review 态）、能产生该模式、类别对应 mode 的动词卡 `due` 改成今天（只改 due，FSRS 按 last_review 处理提前复习）；最早到期者优先；每天最多 `es_conj_pull_per_day`（默认 10）张，`es_conj_pull_batch` 保证同一天幂等
- **不规则动词：reading/listening 不埋 creating**（`es_conj_irregular_no_bury`，默认开）：`bury_siblings`、故事词表的 sibling suppression、每日目标的可用估计三处一致
- 复习：翻面后 `#conj-rating-row`（快捷键 `u` ✓ / `i` ✗）；`POST /api/review` 多带 `conj_ok` + `sentence_id`，撤销同时撤销变位评分。**识别卡的槽位标签只在背面**（正面会泄露答案），creating 正反面都有；背面加模式名
- 设置页 Spanish：「Konjugations-Musterkarten」开关（`es_conj_enabled`，默认开）、目标保持率（`es_conj_retention`，默认 0.90）、提前拉取上限、不规则动词埋卡例外、两个评分快捷键、全部模式卡在两种 mode 下的状态表。快捷键另有顶层「⌨️ Shortcuts」设置页（不再折叠在 Review 里）。`GET/PUT /api/es/conj-settings`、`GET /api/es/conj-patterns`
- 句子对象多 `conj_pattern` / `conj_pattern_label` / `conj_rating`（`database/stories._hydrate_sentence`）
- 测试见 `tests/test_conj_patterns.py`、`tests/test_conj_pullforward.py`

## 西语时态信号词与 LLM 德语译文（#1481）

谷歌翻译保留意思但丢时态：德语不分 Indefinido/Imperfecto，Perfekt 与 Präteritum 几乎通用，Daniel 从德语译回西语时因此常选错时态。

- **生成**：带槽位的动词句在词表行里多一个 `— context: …`（`verb_slots.tense_context()`），规则 `ai._TENSE_CONTEXT_RULE` 要求语境让该时态成为唯一自然选择（ayer / siempre / esta semana / ya …）。单语言与 🌐 多语言提示词都用
- **翻译**：`_fill_translations`（谷歌）之后 `ai._retranslate_tense_sentences()` 把**有 `verb_slot` 的句子**一次性交给 `DEFAULT_MODEL`（`translate_tense_sentences`，purpose `tense_translate`）重译，按 `verb_slots.tense_cue_de()` 用德语信号词体现时态（只列本批出现的时态）。失败或某句缺失 → 保留谷歌译文，绝不阻断故事；其它句子仍只走谷歌
- **时态说明（#1485）**：同一次调用返回 `why`（1–2 句德语，点出信号词），存 `story_sentences.tense_reason`。卡背「Warum diese Zeitform?」（`askTenseQuestion()`）有 `tense_reason` 时**直接显示、不发请求**，问答两条都放进对话历史，追问照常走 `/api/sentence-question`；旧句子没有说明时保持原行为
- **开关**：设置页 Spanish「Zeitform-Signalwörter」，`app_settings.es_tense_cues`（默认开，`conj_patterns.tense_cues_active()`）；关闭时提示词与调用次数与之前一致
- 测试见 `tests/test_verb_slots.py`

## 西语今日时态（#1434、#1438）

七个时态同时出现、人称还按频率加权，练起来太乱。现在**每天只练一个时态**，时态内的人称按**固定顺序**轮：yo → tú → él → nosotros → vosotros → ellos（`verb_slots.PERSONS`，包含 vosotros，人称权重在此模式下被忽略）。

- **`tense_focus.py`**：设置存 `app_settings.es_tense_focus`（JSON `{enabled, tenses, days, anchor_date, anchor_index}`），默认开启、七个时态按 `languages.py` 的规范顺序（Presente → Indefinido → Imperfecto → Perfecto → Futuro → Subj. presente → Subj. imperfecto），`days`=每个时态持续几天（1–30）。当天时态 = `tenses[(anchor_index + 天数差 // days) % n]`，到头回绕。没有锚点时 `settings()` 把「今天、第 0 个」写进去。用户只勾选参与的时态，顺序永远是规范顺序。`current()` 全程不抛异常（失败返回 None = 回到旧逻辑）
- **改 `days`/`tenses` 会以今天重新锚定**，并保持「今天的时态」不变（它被取消勾选时回到第一个）；`step(±1)` = 手动前进/后退一个时态，从今天起算
- **`verb_slots.assign_slots` 聚焦模式**（#1475 起没有共用指针）：**每张卡各自轮换**——该词在该时态用得最少的人称（`database.verb_slot_usage_by_word()`，主句 + 旧的 `followup_word_id` 行，功能已移除）→ 本篇故事已分给别的卡次数最少 → 全部词汇里该槽位用得最少（`verb_slot_usage`）→ 该词最久没用 → PERSONS 顺序。所有类别（reading/listening/creating、普通动词、形态卡）都一样；**按真实使用频率加权（#1479，默认开）**：设置页「Zeit des Tages」的「Personen nach Häufigkeit gewichten」（`es_tense_focus.weighted_persons`）开着时，排序键改为 `(该词次数 + 本篇已分配次数 + 1) / 人称权重` → `(全局次数 + 1) / 权重` → 最久没用 → PERSONS 顺序，权重取 `verb_slots.weights("es")["persons"]`（即可编辑的「Verb slot weights」，默认 3s 47 / 1s 22.5 / 2s 12 / 3p 11 / 1p 7 / 2p 0.4）；长期每张卡各人称的占比≈权重占比，权重 0 = 不选。`verb_slots.focus_person_weights()` 是唯一入口（关 → None = 均匀轮换），不规则动词组内（`pick_person(..., weights=)`）用同一份。原来的共用指针让一篇故事里的卡互相依赖，同一天引入的形态卡还会全部拿到同一个人称。该时态里没有形式的卡片走旧逻辑。形态卡（#1296）时态仍是卡片固定的。不写任何持久化的使用计数，不新建表
- **其它动词的时态配比（`verb_tenses`）**：设置页「Zeit des Tages」的「Andere Verben: eigene Zeiten statt Zeit des Tages」（默认关，打开时预填 Indefinido 80 / Imperfecto 20）。开着时**非形态卡的动词**不跟今日时态，而按权重选时态（`verb_slots._assign_focus` 的 `pick_tense`：本篇已选次数 → 全局历史，均按 `(次数+1)/权重`，长期占比≈权重占比）；**形态卡照旧跟今日时态**，形态卡引入闸门不变。存 `es_tense_focus.verb_tenses`（`{code: 0–1000}` 或 null，全 0 → 400）
- **API**：`GET /api/es/tense-focus`（`{settings, current, available}`）、`PUT`（部分更新，校验失败 400）、`POST /api/es/tense-focus/step`（`{delta: 1|-1}`）。设置页 Spanish 区块「Zeit des Tages」在最上面
- **creating 卡按不规则类型选人称（#1440）**：`conj_patterns.focus_persons(lemma, tense)` 按动词在该时态的不规则类型给出人称表。三种情形：① 规则动词 → `[]`，仍走 yo→ellos 指针；② 单个动词型（kind=`verb`：ser/ir/estar… 或 Sonderform）→ 全部六个人称；③ 其余不规则动词 → 每个不同 pattern 取一个人称，不规则的在前（`pensar` → 1s、1p，`salir` → 1s、2s，`tener` → 1s、2s、1p；无历史时取组内第一个）。**`focus_groups()` 给出人称组（每个 pattern 一组），`pick_person(group, tense, usage)` 按历史轮换**（强变位 Indefinido 因此 yo→tú→él…，不再永远只练 yo）。**同一篇故事里已分给别的 creating 卡的槽位作为第二排序键**（`pick_person(..., local=)`，本议题起）：同一天引入的形态卡历史完全相同，原来每篇故事全部拿到同一个人称（某天全是 tú）；现在按「该词历史 → 本篇已分配次数 → 最久没用 → PERSONS 顺序」选，同历史的卡铺开到不同人称。特例：`y_3rd` 只有出现新 y 的人称（leyó/creyeron）算例外，仅加重音的人称（creíste、creímos）并入规则对照组（`creer` → `[3s,3p]`、`[1s,2s,1p,2p]`）；只有拼写变化的动词（llegar、buscar）保留规则对照组，人称同样轮换（`llegar` Indefinido → `[1s]`、`[2s,3s,1p,2p,3p]`）。有计划时主句取计划第一个人称且**不移动指针**。reading/listening 卡行为不变
- **测试**：`tests/test_tense_focus.py`；`tests/conftest.py` 的 autouse 夹具默认把 `tense_focus.current` 打桩成 None（其它测试断言旧轮换），用 `@pytest.mark.tense_focus` 退出
- **形态卡的「引入闸门」（#1438，单向，不是每日过滤器）**：形态卡（#1296）固定自己的时态，今日时态只决定它**什么时候被引入**；引入之后就是普通卡，按 FSRS 到期复习，与当天是哪个时态无关。`database.sync_form_card_pause(focus_tense)`：今日时态加入已释放集合 `app_settings.es_form_intro_released`（JSON 时态码列表，只增不减，设置页箭头前进/后退也会释放那个时态）；只把**还没释放时态的 `new` 卡**设为 `state='suspended'`（`pre_suspend_state` 记 `new`），卡 id 记进 `app_settings.es_tense_focus_paused`；learning/review/relearn 永不暂停。标记里时态已释放的卡被恢复，之后天天留在队列里（没做完的 Presente 明天还在）；关闭聚焦时恢复全部标记卡且不改释放集合。手动挂起、leech、★ List 的卡不在标记里，永不动；被搬进 `Saved` 的卡留在原地并移出标记。幂等，返回变动张数
  - **一轮结束后自动关闭**：七个时态都引入过之后（`tense_focus.sync_form_cards()` 发现设置里的全部时态都在 `es_form_intro_released`——有序列表，按引入顺序追加——且今天的时态不是最后一个），今日时态自动关闭、恢复全部标记卡，回到模式调度器（聚焦模式会绕过它）；想再来一轮要在设置页重新打开并清空 `es_form_intro_released`
  - **为什么不在每个到期查询里过滤**：到期/计数/队列/统计约十条查询，每条都加一个条件迟早漏一条；`suspended` 本来就被所有地方遵守
  - **同步点**：`ensure_daily_targets`（lang 为 es 或多语言时）**先暂停、再补每日目标**，任何一次取队列都会经过它（每个 Anki 日换时态时自动生效）；`PUT /api/es/tense-focus`、`POST .../step`、`POST /api/es/irregular-form-cards` 带 activate 时立即同步并失效内存队列。`tense_focus.sync_form_cards()`：聚焦开启但 `current()` 失败时什么都不做，避免一次抖动把全部卡恢复

## 每日 50 张卡自动补充（#1281）

设置页的 **Daily card target** 开关默认开启；仅针对中文，按现有 Anki 学习日边界计算。当天到期且可学习的不同卡片与当天已经作答的不同卡片合计不足 50 时，从 Leech、★ List 交替补入，两个列表内部按 SUBTLEX-CH 整词词频排名升序（未收录排末尾）；一方耗尽后继续使用另一方。重复作答只算一张卡。为遵守同词卡片的埋藏规则，每天每词最多自动补一张，且跳过当天已经安排或作答的词；候选不足时只补现有可用的卡。

`database/daily_target.py` 在 SQLite 事务内计算缺额、选卡、重置并记录当天补卡 ID 和下次来源，防止并发请求或刷新重复补入。自动补入的卡移入当天 Daily 分类子牌组，完全重置为 `new`，不改同词其他卡、不删除作答历史。**#1412 起补入的卡不再豁免 `new_per_day`**：补充只在叶子牌组（含 #1372 类别绑定）和根牌组 All 的类别上限内补卡，已补入的卡同样受上限约束（例如把 Listening 调成 0，当天已补的 Listening 立即消失，缺口由其它类别补）；另外仍遵守删除、埋藏、暂停、未来牌组和类别开关；关闭自动补充不撤回已经补入的卡，也不修改 preset。补充入口覆盖牌组列表、直接复习以及故事生成（包括早晨 cron），发生补卡时清空内存队列。

Leech 中文列表默认按词频排列并显示排名，同时保留其他排序。每行 **Set as New Card** 完全重置该词当前标记为 Leech 的卡，保留原牌组与健康卡；原 **Unleech** 继续只解除 Leech 并恢复原进度。`POST /api/cards/bulk-leech-new` 接收 `{word_ids:[...]}`；`GET/PUT /api/daily-target` 返回 `{enabled:bool,target:int}`。

**按语言设置（#1386）**：每日补充对每种语言各自独立，`GET /api/daily-target?lang=`、PUT body 可带 `lang`（默认 `zh`，非法值 400）。中文设置键保持不变（`daily_target_enabled` / `daily_target_batch` / `daily_target_next_source` / `daily_target_count`），其它语言加后缀 `_<lang>`；西班牙语默认**关闭**，中文默认开启。目标数量可在设置页按语言修改（整数 1–500，默认 50，键 `daily_target_count[_<lang>]`；PUT 可带 `enabled` 和/或 `target`，先全部校验再写入）；调低不会撤回已补入的卡。西语排名取 `resources/es-lexicon.json.gz` 的原形频率排名（形态卡 `tener · Indefinido` 用 ` · ` 前的原形，自反动词 `quejarse` 找不到时去掉 `se` 再查）；补入的西语卡落在 `Español::<日期> · <类别>`（牌组 `lang='es'`，预设用 `_ensure_lang_preset`）。**类别配比（#1390）**：设置项 `creating_pct`（0–100，键 `daily_target_creating_pct[_<lang>]`，空串 = 不配比）决定补入的卡里 creating 占多少，其余给 listening/reading。西语默认 50，中文默认不配比（原行为）。每次选卡挑当前偏差最大的一组。改配比后，当天**还没作答的**补入卡会与它在 Saved 里挂起的同词兄弟卡互换（换下的卡回 Saved 挂起），所以当天就生效；Leech 来的卡没有 Saved 兄弟，不换。**互换只换进还有新卡余量的类别，配比只数可见（未被上限隐藏）或当天已作答的补入卡（#1414）**：否则 Listening 绑定 Neue/Tag = 0 时，Creating 卡被换成看不见的 Listening 卡，每次保存设置都再换掉几张（生产 2026-11-02 只剩 3 张 Creating）。某类别没有余量或被关闭时只跳过该类别，不排除整个词，缺口由其它类别补满（#1416；原来会把同词另一类别的卡也排除，生产上补充一张都加不进来）。`ensure_daily_targets(lang)` 是各路由的统一入口（`lang` 为 None/multi 时遍历全部语言）；`daily_target_card_ids()` 返回所有语言当天补入卡的并集。

## 故事生成

- 每个类别（阅读/听力/写作——界面顺序也是这个）独立生成自己的故事
- 每个目标词汇恰好对应一个句子（1:1 按位置映射）；`create_story()` 每次插入新行——重新生成 = 新增一行，旧故事永久保留
- 提示词要求：连贯叙事、相同人物、每句 ≤15 字、背景词汇 HSK 1–2

**模式（mode）：**
- `story`（叙事）| `qa`（问答）| `expository`（说明文）
- `kahneman` ——《思考，快与慢》认知偏误风格（`data/kahneman_chapters.json`）
- `paste` ——用户在设置弹窗粘贴任意内容（#396）；自 #481 起复用 briefing 管线（`generate_briefing_sentences(generic=True)`，内容摘要框架措辞），因此同样有上下文句、Python 校验与事实核查；**模型下拉框可选（#910）**，默认仍是占位项「Server: BRIEFING_MODEL」——那是这条管线唯一验证过的配置，但锁死的理由（DeepSeek 审查**新闻**）对粘贴的任意素材不成立，同 `knowledge` 在 #561/#640 的解锁。占位值 `routes/story.SERVER_MODEL_SENTINEL`（前端 `SERVER_MODEL_VALUE`，两处拼写必须一致）不在 `ALLOWED_MODELS` 里，只有 `paste`/`contextsummary` 两个分支认得它，所以路由层的 `_requested_model()` 只为这两个模式放行它——别的模式收到它会当无效模型回落，绝不会被当成模型名发出去。**#1011 起没有任何模式锁死模型**：唯一的理由是新闻，而新闻抓取已删除
- `contextsummary`（Kontextsummary，#1011，原 `briefing` / News flow，#399/#444；#1027 按「早晨简报」重塑）——AI 写一篇**连贯的内容总结**，目标词各恰好出现一次，但**不是每句都含目标词**——目标词句之间是上下文句（承载数字/事实/人名）。含目标词的句子成为卡片，前面的上下文句显示在卡片正面。这类卡片没有标题（concept_zh 为空）。
  - **Daniel 的用法就是「早上读一遍简报，顺手把当天的词复习掉」**（2026-09-01 明确），#1027 的三条改动都从这一条推出来：
  - **上下文句由 AI 直接写德语**（JSON 里 `sentence_de`，目标句仍是 `sentence_zh`），存 `story_sentences.context_de`；中文那一侧 `reasoning_zh`（背景弹窗）反过来变成谷歌翻译的派生物。#444 时是反的——中文原文 + 谷歌译德语——但他读的恰恰是德语那半，转一手的德语不像简报。`ai._fill_briefing_context()` 按 `zh_annotate.cjk_ratio` 判方向：模型不守契约写了中文上下文，仍按旧方向翻译，**绝不把中文当德语存进 `context_de`**（#904 那类错语言入槽的故障是静默的——谷歌翻译对 de→de 原样返回，下游没有任何地方会发现）
  - **要求覆盖素材全部要点**：提示词里「【覆盖面，最重要的一条】」+ 放宽两条数量限制——`BRIEFING_MAX_CONTEXT_RUN=3`（原来相邻最多 1 句上下文）、`BRIEFING_MAX_SENTENCE_FACTOR=3`（原来总数 ≤ 词数 ×2）。旧的那对限制是为「别注水」写的，和「说完整」正好反向；`_dedupe_consecutive_briefing_context()` 因此也改成把超长的一串截到上限，而不是塌缩成一句
  - **分块时把素材分掉，不是每块都概括全文**（#1029）：`_generate_briefing_story_sentences()` 按「Words per AI call」（默认 `MAX_NEWS_BATCH=10`）切词，原来**每块都拿到完整素材**——76 个词 = 8 次调用 = 同一份通讯被概括 8 遍。现在 `_split_material()` 把素材切成和调用次数一样多的**连续**片段（只在段落边界切，段落不够按句子边界；调用数 ≤ 素材条数时改为把整条素材分组，一条都不丢），片段带 `section_label` 进提示词并附一条「只总结这一段」的规则。**切不出那么多份就整体回落到旧行为**（很短的素材、一整段没有分隔的正文）——宁可重复，也不要把几十个词塞进一次调用撑爆 8192 输出预算
  - **素材是摘要不是转录**（`routes/story._contextsummary_material`，与 knowledge 模式的 `_knowledge_material` 分开）：`transcript_zh` 被截断在 15000 字，而通讯正文经常超过——在残缺素材上要求「全部信息都要出现」这条规则根本不成立。取 `summary_de` 并剥掉 `<p>/<b>` 标签（`podcast._summary_to_plain_text`），没有摘要才回落转录。**knowledge 模式仍读转录不变**（#661 是 Daniel 明确要的）
  - **素材来自知识库，不再抓新闻**（#1011）：设置弹窗复用 knowledge 模式那个素材多选器（`episode_ids`，`KNOWLEDGE_SOURCE_MODES` 前后端各一份），`_knowledge_sources()` 产出的 `{title, kind, url, material}` 适配成 briefing 管线要的 `{url, title, text}`。`url` 仍是应用内详情页（#790），所以卡片上的来源行点开是那条素材的摘要弹窗
  - **整条新闻抓取已删除**：`news_fetcher.py`、`ai.summarize_news_items()`、`_auto_news_articles()`、`GET /api/news/status`、`database.get_today_used_article_urls()`、设置弹窗的新闻面板，以及 `init_db()` 里那段把 `mode='briefing'` 种进 `pregen_config` 的代码，全部不存在了
  - **不在 `_PREGEN_MODES` 里**：选素材是一次性的人工动作，同 knowledge/book
  - **句子必须是中文里真会这么说的话（#1036）**：目标词是当天到期的卡，不是为这份素材挑的词——`弹钢琴`/`调情`/`青春期` 在新闻里根本无处安放。原来提示词硬性要求每个词都出现，模型只剩三条路，而且三条都走过：硬塞（`欧盟新名单将诅咒俄罗斯的行为`、`Kallas没有调情`）、写元句（`电影导演没有出现在这段报道中`）、或者放弃 → 兜底句 `我学了X这个词。`（2026-09-03 那篇 66 句里有 11 句）。三处改动：
    - **`off_topic` 逃生口**：塞不进素材的词写一句**与素材无关的自然日常句**，标 `off_topic: true`、`article_idx: null`、排在数组最后。这类句子照常成卡，但**不挂来源链接、不消费待附的德语上下文**（那些上下文属于下一句真正的目标句，在这里吞掉就等于丢掉一段简报），事实核查里也整行换成「不用核对」——它本来就不该符合原文
    - **校验和事实核查每轮都跑**：`validation_retried`/`fact_check_done` 原来是**一次性开关**，于是「补漏 N 个词」的第 2、3 轮既不过 `validate_briefing_items` 也不过 `fact_check_briefing`，直接进库。Daniel 挑出来最离谱的句子（`你过奖了，我只会弹钢琴`）全部出自那些轮次。补漏轮只问剩下的几个词，多出来的调用是小的
    - **`ai.check_briefing_naturalness()`**：另外两道检查都不问「中文这么说吗」——`封闭领事馆`/`摘下目标`/`贵族和外来力量` 字数对、事实也对，就是不是中文。这道检查只看含目标词的中文句（德语上下文句是简报不是例句），命中的走**已有的** `_repair_briefing_sentences(naturalness=True)` 定点重写，不整篇重生成。失败一律返回空表，绝不阻断生成
  - **前端的上下文块按模式判断，不能按 source_url 判断**（`_hidesInlineContext()`）：#931 用「source_url 是应用内链接」当作「knowledge 模式」的代号，而 contextsummary 的素材同样来自知识库、URL 形状一模一样——按 URL 判会把它的上下文块整块抹掉，而那正是这个模式存在的理由。**导航仍按 URL 判**（应用内链接必须弹窗而不是开新标签页），只有「上下文块 vs 💡 弹窗」这一处按模式判
- **取消生成（#828）**：加载页的 Cancel 按钮 → `POST .../cancel` 把 progress_key 记进 `ai._cancelled_keys`。**检查点挂在 `ai._set_progress()` 里，不是在 `routes/story.py` 里散布几处显式检查**：每种生成模式本来就在每个阶段（重试、翻译开始、逐句翻译进度）调它，挂在那里等于所有模式的每一步都免费获得中断能力，以后新增的模式也自动继承。另外 `_generate_and_store` 在 `database.create_story()` **之前**再查一次——上面的活儿白干无所谓，写进库的故事不是。标志必须在生成线程的 `finally:` 里 `ai.clear_cancel()`，否则下一次同一牌组的生成一启动就被旧标志掐死。`_fill_translations` 的兜底 `except Exception` 要放行 `StoryCancelled`（取消不是翻译失败）。取消后 `_story_progress` 条目被删掉，所以 #821 任务指示器和「Story ready」横幅都不会再提这次生成
- **旧 `news`（#512）和 `briefing`（#1011）模式已移除**：新故事生成一律拒绝这两个标识符（`_generate_and_store` 抛 `ValueError`）；但历史故事仍能正常展示，且 Again 单句重生成仍复用 `ai.generate_news_sentences`（`generate_sentence_for_word` 保留该分支，历史 news/briefing 用 `generic=False` 的新闻措辞，`paste`/`contextsummary` 用 `generic=True`）——不影响旧数据
- contextsummary/paste 共同点：每句带 `source_url`，复用 kahneman 的概念框/背景弹窗 UI；素材内容存 `stories.gen_params.articles` 供 Again 重生成复现同一批内容（paste 的文章通过 regenerate 的 POST body 传输；contextsummary 的由服务端按 `episode_ids` 现建，不走 body）
- **知识模式对所有语言可用（#806）**：素材是什么语言无所谓，决定输出语言的只有提示词。所以它有独立开关 `features.knowledge_story_mode`（所有语言 True），**不和 `extended_story_modes`（kahneman/paste/contextsummary，仍只有中文）捆在一起**。中文走可自定义的 `DEFAULT_PROMPT_TEMPLATES["knowledge"]`，其它语言走 `ai._KNOWLEDGE_PROMPT_NON_ZH`（同样的规则，目标语言输出）。`contextsummary`/`paste` 仍只有中文，所以 `generate_briefing_sentences()` 没加 `lang`——加了是死代码
  - **匹配必须接受变位形**：提示词允许模型调整词形（`réduire` → `a réduit`），不允许法语句子根本写不通顺。`ai._card_surface_forms()` = 词典形 + `entry_forms` 里的全部变位/词形。**漏存变位的代价在这里第二次出现**：匹配不上 → 句子被丢弃 → 该词拿到兜底句。非中文的兜底句是词本身加句号，不是「我学了X这个词。」
- **每种语言一套调度预设（#806）**：`_ensure_lang_preset()` 在某语言首次建牌组时复制默认预设，命名为牌组树根（`Français`/`Español`）。**中文仍然走 `_ensure_default_preset`，绑定一个字节都不许动**（preset id=2，见 #629 的教训）
- `knowledge`（#482，原 `podcast` 模式，#654 改名以配合「知识库」泛化）——从已摘要的知识库素材（播客/视频/文章均可，`database.get_episode(episode_id)`）生成句子：素材文本优先取该条目的 `transcript_zh`（截断到 15000 字），无转录时才降级用 `summary_de`（#661；#561 曾改用摘要纯为省成本/延迟，实测一次约 $0.003 后确认没必要，副作用是输入变回中文全文更容易触发 DeepSeek 内容过滤，敏感话题走设置弹窗下拉框换 GPT 重新生成）。走**自己那条精简管线**（`ai.generate_podcast_sentences`，#561）：无上下文句、无事实核查、无整批校验重试，每句都必须含一个目标词。要上下文句和事实核查的知识库素材走 `contextsummary`（#1011）。`episode_id` 沿用 kahneman 的 `chapter_ids` 传参模式（GET 查询参数/regenerate POST body/gen_params），设置弹窗提供单选条目选择器（仅列 `status=summarized` 的条目）；不在早晨预生成 `_PREGEN_MODES` 里，因为选素材是一次性的。**历史 `mode='podcast'` 故事仍能展示和做 Again 单句重生成**——只在生成*新*故事时拒绝旧标识符（`ValueError`）

---

## 🌐 Languages：跨语言混合复习（#1378）

主页 `All` 下面的 **🌐 Languages**（多于一种语言在用才显示）：所有**已启用**语言、所有类别的今日到期卡一起复习，共用**一篇**故事，每句用该句目标词的语言写——练脑内快速切换语言。每张卡的调度照旧，这只是一个视图。

- **伪语言代码 `multi`**，作为 `lang` 参数走已有的混合复习接口（根牌组 `All` + `category=unified`）。前端 `_multiLangSession` 为真时 `_langQ()` 返回 `lang=multi`；回主页/开始别的会话都会复位，否则会漏进语言标签的请求
- **查卡只改一个瓶颈**：`database.get_descendant_leaf_deck_ids(lang="multi")` = 不在 `get_disabled_langs()` 里的语言的叶子牌组（#1252 默认关掉 fr）。队列键、`stories.lang='multi'`、进度键都和单语言会话分开
- **一次 AI 调用**：`ai.generate_story(lang="multi")`，词表每项带 `[Chinese]`/`[Spanish]`，提示词不可自定义。匹配/补漏/动词槽位/翻译都按**每张卡自己的语言**（`card["word_lang"]`）；中文卡只匹配 CJK 句、其它卡只匹配拉丁字母句
- **`story_sentences.lang`**（可空，NULL = 故事的 lang）：TTS、分词、`verb_slot_usage` 都按它走，所以多语言故事里练过的西语槽位也计入轮换
- 只支持 `story`/`qa`/`expository`；Again 单句重生成用卡片自己牌组的语言
- 复习时顶栏隐藏语言标签（#1424）；跨语言复习使用中性色，卡片语言由面包屑显示（#1645）。

## All：新故事 / 沿用已有句子（#1723）

主页点 **All**（单语言和 🌐 多语言都一样）先弹出选择框 `#all-start-modal`（`review.js` 的 `openAllStartChoice()` / `confirmAllStart()`）：
- **✨ New story**：原行为（今天已有统一故事就直接用，没有就打开故事设置）
- **♻ Use existing sentences**：零故事生成。`GET /api/story/{deck_id}/unified/existing?lang=` 对 `_get_cards_for_story()` 的每张卡取 `get_latest_sentence_for_word()`（按 `generated_at` 倒序，所以今天生成的优先，否则用以前的），拼成虚拟故事（`id: null`，`existing: true`），**不写库**。没有句子的卡只显示单词
- 前端标志 `_existingSentencesSession`：开着时 `loadCard` 的异步补句跳过 `/api/story/.../unified`（那个端点会生成故事），直接走 `/api/sentence-for-word`；其它入口（`startReview`、`startReviewUnfinished`、`startReviewMixed` 不带 existing）都会复位它
- `get_latest_sentence_for_word()` 排除旧 Folgesätze 行（`followup_word_id`）
- Again 单句重生成照旧（那是另一个功能）。测试 `tests/test_all_existing_sentences.py`
- **记住当天的选择（#1728）**：选过一次后，当天再点 All 不再弹框，直接按同样方式开始。存 `localStorage.allStartChoice` = `{day, existing}`，`day` 是 now−4 小时的本地日期（`_ankiDayKey()`，对应默认 4 点日界）；次日自动失效。设置 → Appearance → Home page「Remember All choice for the day」（`allStartRemember`，默认开；关闭时清掉已存的选择）。测试 `tests/all_start_choice.test.cjs`
- **All 行的 L/R/C 胶囊（#1728）**：只有一种语言时与该语言行的胶囊完全相同（`_langPillsHtml`）；多语言时是 `_allMultiCatPills`，点击走 `startReviewMultiCat` = 单类别的 🌐 会话（`startReview(..., multi=true)`），计数 = 各语言 `lang_cat_counts` 之和；这些胶囊没有 ⏸/⚙/↺（它们会同时作用于所有语言），只有 ⚡ 速度模式

## Archive：故事与学习会话的回看（#1023）

应用生成的两样东西一直没有回看入口：**每一篇故事**和**每一次学习会话**，数据早在库里（`stories` / `review_log`），界面上够不着。主页导航行 `📜 Archive`，两个标签。

- **不是 Browse 的一部分**：Browse 是「他拥有的词」这个箱子，Archive 是「发生过什么」的记录，两种东西
- **Stories**：`GET /api/stories`（元数据，不带句子——一篇 knowledge 模式的故事句子很大）+ `GET /api/stories/{id}`（单篇带全部句子）。`database.list_stories()` **排除 `category='again'`**：那些是 Again 单句重生成的哨兵行，不是给人读的故事。每句的目标词可点进词条，📝 Prompt 复用 #697 的 `GET /api/story-prompt/{id}`
- **Sessions**：`GET /api/sessions` → `database.get_study_sessions()`，**从 `review_log` 按停顿切分**（`database.SESSION_GAP_MINUTES = 30`），**不建表、不写第二套记账** —— 同 #821 的道理，平行的会话表迟早和统计读的那份日志漂移
  - 切分在 Python 里做，不在 SQL 里：跨版本可靠的窗口函数不能指望，而行数很小；`max_rows` 兜住往回看的深度
  - **留存率只算 `state='review'` 的行**：学习步骤里按 Again 不是 lapse，混进去会让每个有新卡的早晨看起来像灾难
  - 评分分布画成**一条**分段条：一次会话过得怎么样是个形状，不是四个数字

---

## 加星句子：改进提示词的正例样本（#692）

复习时读到写得好的句子，就地按 **Shift+F** 或点卡背工具条的 ☆ 加星；之后在 Browse 的 **⭐ Sentences** 视图集中回看。判断一句话好不好只有读到它的那一秒才可能，事后翻故事历史回忆不起来 —— 这是这个功能存在的全部理由。

- `story_sentences.starred` / `starred_at` 两列，**不新建表**：加星是句子的属性，多一张表只是多一次 JOIN
- **Again 重生成的句子自动通吃**：它们本来就是 `story_sentences` 行（存在 sentinel category `again` 下，见 `store_again_sentence`），无需特例 —— 而新生成的句子恰恰最需要被评判
- **列表必须带出生成上下文**：`get_starred_sentences()` 从 `stories.gen_params` 解出 `mode`/`model`/`episode_id`，再带上牌组名与 `source_title`/`source_url`。一句脱离了"是哪个提示词生成的"的好句子，对改提示词毫无用处
- **提示词只链接不复制**（#697）：提示词已经在 `stories.prompt_text` 里，列表只带 `story_id` + `has_prompt`，全文由 `GET /api/story-prompt/{id}` 按需取。**绝不内联全文** —— 一份 knowledge 提示词含上万字转录，500 行列表会变成几十 MB
  - `knowledge` 模式原来存的是占位符 `"knowledge mode — item N (kind=video)"`，正在调的那个模式恰恰读不回提示词。现在 `ai.generate_podcast_sentences()` 返回 `(sentences, prompt)`（与本模块其它生成函数一致），存的是**实际发出去的**提示词并跨轮拼接 —— 补漏轮带 `extra_hint`，事后重建的版本并不是写出这些句子的那一份
  - **提示词为空是正常状态**，不是错误：旧故事早于该列，且离线快照会主动清空它（`scripts/offline_sync_server.py`）。界面必须说明原因，不能显示空白框
- **前端是独立渲染分支**：Browse 其余所有过滤（`_filteredBrowseWords()`）都是**按词**过滤的，加星是**句子**级实体，塞不进那条链。切到任何按词的过滤/搜索/排序时用 `_leaveStarredView()` 自动退出，免得标签高亮和列表内容说两套话
- 复习时的加星是**乐观更新**：复习途中按钮卡住比星标没存上更打断节奏；失败回滚并报错
- 没有句子的卡（还没生成故事，正面只显示单词）不显示该按钮

---

## 知识库（Knowledge Base，#650–#655）

- **Spotify 单集分享（#1238）**：网页加链接、Signal Note to Self、邮件 URL 都走 `knowledge.ingest.ingest_url` → `knowledge/spotify.py`。支持普通、国际化、embed 单集地址及 `spotify.link`（只允许跳转到 Spotify）；节目/歌曲地址明确拒绝。
  - 公共 embed 元数据识别节目与单集；先查已有 RSS，再查 Apple iTunes podcast 目录。RSS 节目名和单集名严格匹配，日期/时长交叉检查，拒绝歧义；只用完整 RSS enclosure，不用 Spotify preview 或加密音频。没有公开 RSS 的独家/下架/旧集会给出明确错误。
  - 使用 RSS GUID 去重，保留原 Spotify 单集链接；不自动订阅节目、不在导入时调用付费 AI。`kind=podcast`、`platform=spotify`、`author=节目名`，之后复用现有转录、摘要与通知链。
  - `process_required` 让三个分享入口继续处理 pending/error/no_transcript 的已有单集；已完成或正在处理的单集不重复执行。邮件导入后直接处理，不等前端按钮。

**#1393 起每日推荐默认关闭**（设置 → Appearance → Home page，`localStorage.homeDiscovery`）；主页导航按钮移到左侧菜单 `#side-menu`（`_SIDE_MENU_ITEMS`，桌面 ≥1000px 常驻，手机 ☰ 或左边缘右滑打开）。首页推荐（#1212）：`GET /api/home-discovery?tz=<浏览器 IANA 时区>` 通过 `database/home.py` 只读选择当天《声动早咖啡》（按订阅源标题、作者或单集标题识别，发布时间换算为当地日期，无当日节目明确留空）。首页功能按钮上方显示入口，点击复用 `openKnowledgeItem(..., 'fulltext')` 和 `doStartListen()`。当地 10 点起每两小时显示三条可阅读且未归档的知识库内容；按日期稳定洗牌、来源和类型交错，按时段前进三条，库不足时显示实际数量。当天播客不在推荐中重复。`static/home-discovery.js` 每分钟及窗口重新获得焦点时刷新首页；不新增定时任务、AI 调用或数据库写入。听读生成仍由用户点击触发现有流程。

播客爬虫（#479）泛化成一个统一的知识库：播客单集、YouTube 视频、报刊文章三类素材走**同一条流水线**（获取 → 转录/正文 → 中文+德语摘要 → 生词标注 → 通知 → 造卡）。总体设计见 `docs/knowledge-base.md`（各阶段 Issue 都引用它）。

- **摘要和卡片忽略广告（#1236）**：原始 `transcript_zh`/全文完整保留，Full text 仍可查看；`ai.build_podcast_summary_prompt()` 给 API 与 NotebookLM 两条摘要路径注入同一条固定规则，`generate_podcast_sentences()` 则在可自定义模板之外给中文、非中文和 Again 路径强制追加卡片规则。两处都忽略赞助口播、联盟推广、产品推销和购买号召，不让它们进入 `summary_de`、`summary_zh`、标题、生词或卡片。讨论广告现象本身的正文仍是内容，不能误删。不增加额外 AI 调用。
- **不新建表，泛化 `podcast_episodes`**：加两列 `kind`（`podcast`|`video`|`article`|`newsletter`，最后一个 #925 加的）、`title_en`。**表名和历史列名故意不改**——改名要重建表+迁移生产库，风险远大于收益，本仓库已有同类先例（`youtube_url` 现在也存文章/播客链接，`word_zh` 对法语存法语词形）。`video_id` 对文章存 `normalize_url()` 去掉跟踪参数后的规范化 URL（`podcast_episodes` 的去重键），`transcript_source` 存 `youtube_captions`/`article`/`tingwu`/`whisper`/`notebooklm`
- **`knowledge/` 包，`ingest.py` 是唯一入库管线**：`ingest_url()` 判断 YouTube 链接走 `youtube.py`（oEmbed 拿标题 + `youtube-transcript-api` 拿字幕，语言优先级 zh-Hans→zh-CN→zh→zh-TW→de→en，找不到任何字幕轨直接 `no_transcript`，**不跑 Whisper**；**YouTube 封锁云服务商 IP，所以服务器上字幕 API 恒返回 `RequestBlocked`，实际走的是 NotebookLM 兜底**，见下条），否则当文章走 `article.py`（`trafilatura` 抽正文，不足 200 字视为失败并抛 `ArticleExtractionError`——付费墙/登录墙/JS 页面绝不能存进库冒充正文，见其 docstring）。界面「粘贴 URL」框（`POST /api/knowledge/add`）和邮件收件（`mailbox.py`）**共用这一个函数**——理由同 #643 加词单一入口：两条平行管线迟早会让修好的坑在另一条上复活
- **ASR 专有名词校正（#1215）**：新生成的 NotebookLM/听悟/Whisper/Groq Whisper 转录在入库后续处理前先经过一次 DeepSeek 校正。模型只返回 `original`→`corrected` 的 JSON 替换表，程序精确替换，绝不接受整篇重写；提示词带素材标题和来源名。不确定、无效 JSON、API 异常都原样回退，不能阻断摘要；文章、粘贴正文、官方 YouTube 字幕和 `DISABLE_AI` 模式不调用。
- **邮件收件（`knowledge/mailbox.py`，#655，#960 起直连 Gmail）**：IMAP 轮询，标题+正文都扫 URL（手机分享到邮件，链接位置因 App 而异）。**收的就是 Daniel 本人的 Gmail 收件箱**（`imap.gmail.com`，凭据与 `SMTP_*` 是同一个应用专用密码），不再是一个专用空邮箱——所以 `conn.fetch(..., "(RFC822)")` 那种隐式设 `\Seen` 的写法绝对不能再出现（#954：白名单检查排在 fetch 之后，第一轮就会把他所有未读私人邮件标成已读），SEARCH 也必须带上发件人条件，别让私人邮件的正文白白经过本进程（同 #755 Signal envelope 那条教训）。cron 只处理**开了自动开关**的发件人（`database.auto_mail_senders()`）；开关一个都没开 = 谁都不处理，绝不是「读不出来所以全处理」
  - 🔴 **记账靠 `mail_message_id`，不靠 `\Seen`（#997）**：原来搜索条件是 `UNSEEN FROM <addr>`，于是 Daniel 早上在手机上扫一眼那封通讯，cron 就再也看不见它了——界面上开关写着 ⚡ Auto，却什么都不会发生，而且没有任何地方会说出原因。已读是**邮件客户端的状态，不是我们的**。现在整个模块对 Gmail 只读（唯一例外是收件箱视图里显式的删除），`conn.select(..., readonly=True)` 让连接自己保证这件事
  - **搜索改成 `FROM <addr> SINCE <日期>`**，下界取「订阅那一刻（`mail_senders.auto_since`）」和「最近 `_AUTO_LOOKBACK_DAYS`=3 天」中较晚的一个：前者兑现界面上写着的「订阅只对以后的邮件生效，不回溯」（一封历史邮件 = 一次付费 AI 调用），后者防止老订阅每轮回扫多年邮件。`auto_since` 只在**关 → 开**那一下写入，重复点已经打开的开关不刷新它，否则窗口会往前跳、中间到的邮件永远处理不到
  - **两段式取信**：先只取信封（`_ENVELOPE_PARTS`）做发件人精确匹配 + Message-ID 去重，确定要处理了才 `BODY.PEEK[]` 下正文。IMAP 的 `FROM` 只是子串匹配，原来那版会先把子串命中的陌生邮件正文拉进本进程再判断（#755 的教训）；顺带也不用每五分钟把已处理过的通讯整封重下一遍
  - **永久失败记进 `app_settings['mail_abandoned_message_ids']`**（保留最近 200 条）：正文太短这类失败重试一百次结果一样，而没有已读标志可用了，不记就等于每 5 分钟重试一次直到滑出时间窗。暂时性失败（网络/AI 抖动）什么都不记，下一轮自然重试（`ingest_url()`/`ingest_text()` 幂等，重试安全）
- **邮件通讯（`knowledge/newsletter.py`，#925）**：Daniel 每天早上收到 F.A.Z. Frühdenker，服务器直接从他的 Gmail 收（#960，不再需要转发规则）。`newsletter@nl.faz.net` 的自动开关由 `init_db()` 用 `INSERT OR IGNORE` 种进 `mail_senders`——用 OR IGNORE 而不是 UPDATE，是因为他在界面上关掉之后，每次部署的重启不能再给他打开。新 `kind='newsletter'`（该列**没有 CHECK 约束**，加值不需要迁移生产库），知识页有独立的 📰 标签且**没有粘贴框**——通讯只从邮箱进来
  - **必须排在 `mailbox.py` 的 URL 分支之前**：通讯正文里有几十个 faz.net 付费墙链接，走 URL 分支等于每轮对每个链接做一次注定失败的网络往返，而真正的内容就在邮件正文里。入库仍走**同一个** `ingest_text()`，只是多传一个 `kind`
  - **入库后立即同步处理**（转录+摘要+通知），同 `signal_inbox.py`——"早上就要读"的语义
  - **`_HTMLTextExtractor` 必须在块级标签处插入换行**（#925 改的）：原来 `"".join(chunks)` 一个换行都不产生，压缩成一行的营销邮件因此整封是**一行**，而 `clean_body()` 是按行删样板的——那一行里只要有 "Abbestellen"，整封正文就被删光。#668 的粘贴正文路径同样受益（原来段落会被粘成一坨喂给 AI）
  - **`clean_body()` 删掉超过 60%（`_MIN_KEEP_RATIO`）时放弃清洗、原样返回**：留几行页脚只让摘要略脏，删光正文是静默失效。宁脏勿空
  - **`IngestError`（正文太短）是永久失败 → 标已读放弃**，其它异常才留着不读重试。cron 每 5 分钟一轮，留着一封永远不可能成功的邮件等于每轮白跑一次（同 `signal_inbox.py` 对粘贴正文失败不进重试队列的判断）
  - **通知里额外带法语**（`podcast._rendition_fr_html`）：中文是 AI 原生的 `summary_zh`，法语复用 `knowledge/rendition.py`。**只对 `kind='newsletter'` 生效**，播客/视频/文章的邮件与 Signal 消息一个字节不变；法语失败只记日志，照常发德/中两份
- **Signal 分享入口（`knowledge/signal_inbox.py`，#749）**：手机把链接分享到 Signal 自己的「Note to Self」，服务器用 #521 早就关联好的**同一个** signal-cli 设备（`SIGNAL_ACCOUNT`）把消息收下来，正文里的 URL 同样走 `ingest_url()`。与邮件收件方向相反、账号相同——`send_signal()` 是服务器→Daniel，这个是 Daniel→服务器
  - **安全防线**：只收下**源账号和目的账号都等于 `SIGNAL_ACCOUNT` 自己**的消息（真正的 Note to Self）——关联设备会同步收到 Daniel 手机发出的所有消息，包括发给别人的，那些一律忽略。作用等同于邮件入口的发件人开关（#960 之前是 `KNOWLEDGE_MAIL_ALLOWED_SENDERS`）
  - **粘贴正文入口（#834）**：消息第一行只写 `text`（小写，大小写不敏感；也接受 `text:` / `文本`）→ 剩下的整条消息当文章正文，走 `ingest_text()`。**关键字必须独占第一行**，否则 "Text von gestern, siehe Link" 这种普通句子会被误认；正文里的**第一个链接自动存为 `source_url`**；标题/作者交给 #833 的服务端 AI 抽取。**粘贴正文的失败不进重试队列**——那个队列在 `app_settings` 里存 JSON（是给 URL 用的），而且正文失败的方式是"太短"，重试一百次结果一样；回执说明原因，重发一次即可。🔴 正文绝不进日志/错误信息/回执（下面 Privacy 那条同样适用）
  - **加词入口（#1041、#1091）**：消息第一行只写 `word`（也接受 `words`/`w`/`词`/`生词`，可跟语言码 `word fr`）→ 后面每行一个词（也接受逗号分隔），逐个走**同一条**加词管线 `routes.imports.add_word_to_list()`（#643），一律 `day='list'` 进 ★ List，回执逐词一行。一条消息最多 20 个词——每词一次约 30 秒的付费 AI 调用，误发一整段的代价必须封顶
    - **裸词免关键字（#1091）**：Daniel 实际上直接发词本身（一条消息就两个字「促进」），从来不写关键字。所以**不含链接、不匹配关键字、且每一行都"像词"**的消息也当加词请求。判定必须保守（`parse_bare_words`：非空行 ≤5，每个逗号切出的片段都要过 `_looks_like_word` —— 长度、句末标点、中文 ≤6 字无空格、拉丁 ≤2 个 token），因为这里没有 Daniel 的明示信号，全靠形状推断，误判 = 一次付费调用 + ★List 里一个错词。分支挂在 **URL 扫描之后**：带链接的消息永远走链接路径
    - **切词/语言判定只有一份**（`_word_pairs`）：关键字版和裸词版共用，否则两条路对"什么算一个词"会慢慢漂移
    - 🔴 **`_add_words()` 必须真的被调用**：#1041 最初只收集了 `word_items` 并发出「已收到 N 个生词」，却从没调加词函数——回执说了话，库里什么都没发生。这类"通知已发但活儿没干"的洞不会有任何地方报错
  - **失败重试靠自己存队列，不是靠"留着不读"**：`signal-cli receive` 一次调用就把消息从 Signal 服务器上取走，不像 IMAP 能把邮件留成 UNSEEN 等下一轮。入库失败的 URL 存进 `app_settings['signal_retry_queue']`（JSON 列表），下一轮优先处理，满 3 次放弃并在回执里说明
  - **新链接入库后立即同步处理**（转录+摘要），不像邮件/网页粘贴那样只入库、等前端另外调 `.../process`——Signal 分享的语义就是"现在就要"。处理复用 `podcast.retry_episode()`（`routes/podcast.py` 的 process 端点背后那个同步函数，脚本进程里直接调用，不起后台线程——脚本跑完就退出，线程会被杀掉）
  - **`podcast.send_signal_text(text, context=...)`（#749 从 `send_signal()` 抽出）是发 Signal 消息的唯一函数**：`send_signal()`（摘要通知）和 `signal_inbox.send_receipt()`（收件回执）都调它，不重复写 subprocess 调用。处理成功时**不重复发一遍摘要**——`send_signal()` 已经在摘要成功后自动发了完整版，回执只发一行简短结果
  - **`receive` 必须带 `-t`，且超时要给足（#755）**：不带 `-t` 的 `signal-cli receive` **不会**"取空就退"，它会一直监听等新消息直到被杀——cron 一次性调用因此永远等到 subprocess 超时，一条都收不到。另外**首轮特别慢**：这个账号自 #521 起只发不收，Signal 服务端攒了大量待投递消息，实测消化超过 2 分钟（原来 120 秒的上限就是这么被撑爆的），所以 `_RECEIVE_TIMEOUT=300`。之后每 5 分钟一轮只有零星消息，秒级返回
  - **`receive` 会把 Daniel 与所有人的对话都同步下来**（#755 实测）：别人的消息正文、附件元数据、已读回执、正在输入指示，全都在返回的 envelope 流里。上面那道安全门挡住了它们入库，但它们**经过了本进程的内存**。所以：**永远不要把 envelope 原文写进日志**，也不要放进错误信息或 Signal 回执——只记 URL 和处理结果
  - `scripts/signal_check.py`：cron 入口，结构照抄 `knowledge_mail_check.py`（同款 PID 锁 + `database.init_db()` 直连）
- **前端：统一素材列表（#936，取代 #653 的四个 kind 子标签）**：一个列表 + 排序栏 + 筛选栏 + **一个 Add 按钮**。kind 从"你放在哪个桶里"降级成众多筛选之一——因为找东西的方式是"上周处理的、那个作者的那篇"，不是"它属于四类中的哪一类"；而且两套并行的列表实现意味着以后每个排序和筛选都要写两遍
  - 屏幕（`_knowledgeScreen`）：`list` 统一列表 / `feed` 某个 RSS 源的单集（**保留独立屏幕**，因为"Load more"是按源翻页的动作，在混合列表里没有意义）/ `mailbox` Gmail 收件箱（#988 从主页独立视图搬进来）/ `subs` 订阅管理 / `tags` 标签管理
  - **订阅只有一个去处（#988）**：顶栏 📡 Subscriptions，两个标签 📰 Newsletters（邮件发件人自动开关）+ 🎙 Podcasts（RSS 源增删）。原来这两半分别藏在 📡 Feeds 和主页 📬 Mailbox 的 👤 Senders 标签里，Daniel 两个都找不到。收件箱每行的 ⚡ 仍是**同一个开关**（`mail_senders.auto_process`），两处不能各说各话，所以 `toggleMailSender()` 同时更新 `messages` 和 `senders` 两份客户端状态
  - **行布局不许依赖断点（#988）**：`.podcast-row-meta` 原来是 `flex-shrink: 0`，而"标题独占一行"只写在 `max-width: 600px` 里（#913）。601–950px 这一段宽度上 meta 的五个 nowrap 元素占满整行，标题被压到接近 0 宽——横向被 `overflow: hidden` 裁掉，纵向照常撑开，中文标题每字一行叠成一个几百像素高的**空白卡片**。现在 `.podcast-row` 恒 `flex-wrap: wrap`，标题 `flex: 1 1 240px`（放不下就整行换行），meta 可收缩可换行。行内 `style="display:flex"` 也搬进 `.podcast-row-title-stack` 了——它曾把移动端的 `display:-webkit-box` 顶掉，`-webkit-line-clamp` 从来没生效过
  - **Reels 不再是"虚拟标签"**（#764 那套按 URL 判 Instagram 的前端拆分）：`platform='instagram'` 现在是库里的真列，`#knowledge-reel` 链接翻译成 `platform=instagram` 筛选。`_isInstagramEpisode()` 优先读 `platform`，URL 判断只作为老行的兜底
  - **筛选状态存 `localStorage.knowledgeFilters`**，读出来时**合并到默认值上**而不是直接信任存的对象——以后新增的筛选轴对老用户不能是 `undefined`
  - 从素材详情返回时 `openKnowledge()` **不传参数**：传了就会重置筛选栏，而"看完一篇回到列表发现筛选没了"是最糟的时机
  - **旧的 `#podcast-<id>` hash 链接永久保留**——已发出去的邮件/Signal 消息里全是这种链接；`#knowledge-<kind>` / `/knowledge/<kind>`（#704）同样保留，落到"该 kind 已预选"的统一列表
- **列表接口的排序与筛选（#936）**：`GET /api/podcast/episodes` 的 `sort`/`order` 走 `database.EPISODE_SORTS` **白名单**（它要拼进 ORDER BY），**未知值回落默认顺序而不是 400**——过期的书签也该看得到列表。筛选轴 `kind`/`platform`/`author`/`tag`/`status` 都**可重复**（轴内 OR、轴间 AND），`kind` 仍接受单值字符串（#936 之前的调用方和书签都是这么写的）
  - **未处理的素材在默认排序下永远排最前**（`processed_at IS NOT NULL ASC` 这一项**写死 ASC、不跟随 `order`**）："还没处理"不是一个日期，翻转方向时不该把它埋到另一头
  - `GET /api/knowledge/facets` 一次返回筛选栏所有下拉的选项（实际出现过的 kind/platform/author/status + 源/标签/列表目录）：筛选栏是一个整体，五个并行请求就是五倍的"画到一半"概率。选项**从数据里推**，不写死——只存在于 Daniel 库里的平台也能出现，不存在的永远不会给出必然为空的选项
  - 归档素材（#940）在 **HTTP 层**默认隐藏（`include_archived=false`）；`database.list_episodes()` 本身保持包含，免得动到既有调用方
- **独立收藏页 `/save`（#681，#835 起三个标签）**：`/add` 的素材版 —— 可收藏的网址，🔗 Link / 📋 Text / 📎 File，同样**不加载 `app.js`**（手机上从别的 App 分享文章时秒开）。入库逻辑抽到 `shared.js` 的 `ingestKnowledge()` / `ingestKnowledgeFile()`，应用的知识页和本页共用一份。**两处都不许直接调 `/api/knowledge/add*`**，有测试守着
- **粘贴正文的元数据由 AI 补全（#833）**：Text 表单是「正文（必填）+ 链接 / 标题 / 作者（都可选）」，留空的由 `ai.extract_article_metadata()` 一次便宜的 DeepSeek 调用从正文**前 3000 字**读出来（元数据都在开头，喂全文是白花钱）。author 落 `channel_id`（文章行本来就用这一列存来源）
  - **三个都填好了就完全不调 AI**；**AI 绝不覆盖用户手填的值**（他看着原文，模型是猜的）
  - **去重在 AI 调用之前**（同 `_ingest_article` 先去重再下载），重复正文不二次付费；去重键仍只是正文哈希，换个标题重贴仍命中已有行
  - 失败一律返回 `{}` 不抛异常（同 `ai.translate_title` 的契约）—— 为一个锦上添花的标题丢掉已经粘好的正文是荒唐的；`published_at` 只收 `YYYY-MM-DD`，模型答「上周三」一律丢弃
  - 标题兜底链：手填 → AI → `fallback_title`（上传时是文件名）→ 正文首行（**截断 120 字**：不换行的粘贴整篇就是「一行」）→ `(untitled)`。原来客户端的 `knowledgeTitleFor()` 已删除，规则只留服务端一份
- **上传文件（`knowledge/files.py`，#835）**：`.txt`/`.md`/`.pdf`/`.docx` → 抽纯文本 → 走**同一条** `ingest_text()`。`POST /api/knowledge/add-file` 只负责「文件 → 文本」，返回契约与 `add-text` 完全一致
  - **未知扩展名报错，绝不「当纯文本读读看」**：一个 .zip 解码出的替换字符看着像内容，会被摘要、入库、做成卡片
  - **抽不出文字也报错**：扫描版 PDF（无文字层）错误信息明说需要 OCR —— 同 `knowledge/article.py` 拒绝付费墙残页
  - Markdown 原样当正文，不渲染成 HTML（摘要提示词吃得下，剥掉之后还得加回来）；10 MB 上限
  - 新依赖 `pypdf`、`python-docx`
- **摘要最上面的德语 Kurzfassung（#971）**：详情页（和故事加载页的摘要弹窗，两者共用 `_knowledgeSummaryHtml()`）摘要区顶部一个可折叠的 `<details>`，极短的德语要点——判断"这篇值不值得读"用的，不是阅读材料
  - **从 `summary_de` 派生，零 AI 调用、零新列**：摘要提示词本来就要求每个 `<p>` 的首句用 `<b>` 包住做本段总结，把这些首句拼起来就是现成的 TL;DR。因此**对库里已有的全部素材立刻生效**，不用重新生成摘要，也不可能和正文说两套话
  - **只取"开头就是 `<b>` 的那个"**（`_knowledgeTldrDe`）：同一份提示词还用 `<strong>` 做段中高亮，`querySelectorAll('b, strong')` 会把那些零碎短语一起拼进去
  - 旧的纯文本摘要没有 `<b>` → 回退成正文前两句；都拿不到就整块不渲染（不显示一个空框）
  - **所有语言都显示这块德语**：下面是 Daniel 用来练的 rendition，上面是他用来做决定的德语原文要点
  - 文本经 `DOMParser` 解析后一律 `_escHtml` 再渲染——同 `_summaryZhHtml` 的规矩，AI 写的文本永远不许自带标记
  - 展开状态存 `localStorage.knowledgeTldrOpen`，**默认展开**（没人看见的 TL;DR 等于不存在）
- **一键复制摘要 / 转录（#943）**：详情页两个 📋 按钮把纯文本放进剪贴板。摘要是 `<p>`/`<b>` 标记、转录是双语两栏，手动选中拖不准。`_htmlToPlainText()` 先把内容过一遍 `_summaryZhHtml()`（转义 → 白名单）再取 `textContent` —— **绝不把模型写的标记原样塞进 `innerHTML`**；语言分支与 `_knowledgeSummaryHtml()` 一致；`navigator.clipboard` 只在安全上下文可用（本地实例跑 http），保留 `textarea` + `execCommand` 兜底
- **朗读摘要 / 全文（#993）**：详情页播放条 🔊 Listen，播放的是**当前屏幕上那一份**（阅读语言的摘要，或 Full text 视图的全文），速度 0.75–2×
  - 🔴 **服务器绝不主动生成语音**（Daniel 2026-08-31 明确要求）：打开详情页零请求，只有按下 ▶ 才调 edge-tts。摘要动辄几千字，自动预生成等于每篇都白烧一次 TTS。唯一的提前量是**正在播的下一段**——没有它每个接缝都要静等几秒
  - **速度走浏览器的 `audio.playbackRate`，不用 edge-tts 的 `rate`**：后者会让同一段文字按每个速度各存一份 mp3（缓存键是文本），而且改速度要重新生成。`playbackRate` 即时、零成本，存 `localStorage.knowledgeTtsRate`
  - **切块在前端**（`_kTtsChunks`，约 180 字，切在句边界），逐块请求已有的 `GET /api/tts-file`——内容寻址 + 永久缓存，所以听第二遍不花钱。**不新增后端端点、不新增表、不新增记账**
  - **行内标注必须先剥掉**：`生态（shēngtài - Ökologie）` 念出来是灾难，罗曼语的 ` (Gloss)` 是德语掉进法语句子里。两种都是括号，所以整组删——丢掉源文里真正的括注是可接受的代价
  - **德语 `summary_de` 整块仍不在播放列表里**：那是他用来做决定的要点，不是学习材料。（#1017 起 TTS **有**德语声库了，见下条——但那只用于生词的德语释义）
  - **两种朗读模式（#1017）**：播放条上多一个下拉框，`Plain`（原样）/ `+ Vokabeln`（每个还不认识的词，先念德语释义再念该词，然后接着念句子）。存 `localStorage.knowledgeTtsMode`
    - **`tts.GLOSS_VOICES` 是给非学习语言用的声库**（目前只有 `de` → `de-DE-KatjaNeural`），**绝不能把德语加进 `languages.py`**：那张表驱动 `/api/langs`、牌组树、主页语言标签栏，加了就会冒出一棵德语牌组树。`get_cached_path()` 先查它，查不到才走 `languages`；`_cache_path` 对非默认 voice 本来就加 voice 前缀，所以既有中文缓存一个字节不动
    - **生词数据源是详情页的生词表（`new_words` / `hsk_words`），不是文本里的行内标注**：罗曼语自 #1001 起根本不插行内标注，解析括号只对中文有效；用生词表则中文和法语/西语走同一条路，而且和屏幕上那张表说的是同一批词（跟着 Summary / Full text 视图切换）
    - **播放列表元素从 `string` 变成 `{text, lang}`**，`_kTtsPlayAt` 按每一段自己的语言取音频 —— 一句话里德语段和中文段各用各的声音。Plain 模式只是给每块打上阅读语言的标签，行为与 #993 完全一致
    - **每个词只在首次出现处念释义**，`used` 集合跨整篇共享；重叠时长词优先，被跳过的短词**不记进 `used`**，它单独出现的地方仍会被念到
    - **模式进播放缓存键**（`ep.id|lang|view|mode`）：切换模式后分段完全不同，沿用旧的 idx 会落到另一句话中间
  - 播放复用 #606 那个手势解锁过的共享 `<audio>` 元素和 `_playSeq` 守卫，否则 iOS 上 onended 驱动的链式播放会被拒绝
- **和 AI 聊这份素材（#945）**：详情页底部 💬 Chat 面板，模型下拉框可选，对话存库，重开素材还在。Daniel 2026-08-25 定的：上下文有转录用转录、没有才用摘要；面板长在详情页里（不做独立页）；**AI 用提问的语言回答**
  - **上下文每轮重建，绝不复制进对话表**：`routes.story._knowledge_material(episode)`（#661 那条规则，import 而不是抄一份），所以重新生成摘要之后 AI 立刻看到的是新的
  - **上下文和规则放在第一条 user 消息里，不用 system 角色**：`ai.py` 全文没有一处 system 消息，而 Anthropic 的 `messages.create()` 把 system 当独立参数——混进 `messages` 会让所有 `claude-*` 模型报错，却在 OpenAI 兼容的那些上照常工作，是最难发现的那类坑
  - **AI 失败什么都不写库**：`database.add_turn()` 一次事务写入问+答两条。存了问题没有答案 = 对话里一个永久的洞；失败时前端保留输入框内容，直接再按一次 Send
  - **两张表不是一个 JSON 列**（`knowledge_chats` + `knowledge_chat_messages`）：追加一轮若要读-改-写整个 JSON，两个标签页同时聊会互相覆盖。`episode_id` 上的外键 `ON DELETE CASCADE` 负责素材删除时清干净（`get_db()` 开了 `PRAGMA foreign_keys`）
  - 模型走 `routes.story._validated_model()`，不认识的回落默认模型并 `logger.warning`（#721 的教训）；成本记账自动走 `_call_api` 的 `log_api_call`，`purpose="knowledge_chat"`
  - **每条消息都会把整份转录（最多 15000 字）重发一遍**，长对话不便宜。先按 Daniel 定的做，嫌贵再加「只发摘要」开关
- **素材元数据层（#935，大方向 #934）**：知识库正在从"按 kind 分四个标签页"改造成"一个可排序/筛选/搜索/分类的素材库"。这一阶段只加数据层：
  - `podcast_episodes` 新增 `processed_at`（摘要**成功完成**的时刻，统一列表的默认排序键）、`author`、`platform`、`manual_fields`、`archived_at`
  - **`author` 不复用 `channel_id`**：后者已经同时表示 RSS 源 URL / YouTube 频道 id / 网站域名 / 粘贴时填的作者，四种含义并存，按它做作者筛选是不可能的。所以只在**真的知道作者**时才写（频道名、uploader、Daniel 手填、播客节目名），网站域名不是作者——宁可留空，等 #937/#938 填
  - `platform` = 素材**从哪来**（`youtube`/`instagram`/`podcast`/`web`/`upload`/`paste`/`email`/`signal`，白名单在 `database.KNOWLEDGE_PLATFORMS`），和 `kind`（它**是什么**）是两个正交的轴，两个都要能筛。**不能由 kind 推出来**：上传的文件、newsletter、Signal 分享全都是 `kind='article'/'newsletter'` 的粘贴正文，所以 `ingest_text(platform=...)` 由每个调用方自己传
  - 四张新表 `knowledge_tags` / `knowledge_item_tags` / `knowledge_lists` / `knowledge_list_items`，访问函数在**新模块 `database/knowledge.py`**（`database/podcast.py` 已经 440 行，而且标签/列表是"怎么组织素材"，不是"怎么抓素材"）
  - **标签名大小写不敏感唯一**（`idx_knowledge_tags_name ... COLLATE NOCASE`）：筛选栏里 `Politik` 和 `politik` 各管一半，比没有标签更糟。`rename_tag()` 改成已存在的名字 = **合并**，这是收拾 AI 造出的近义标签的唯一出口
  - **`knowledge_item_tags.source`（`user`/`ai`）是硬边界**：`set_item_tags(source=...)` 只替换**同 source** 的行，所以 AI 重新打标签永远删不掉 Daniel 手打的，反之亦然。手动打一个 AI 已经猜到的标签会把它**升级成 `user`**（他认领了它）。别处不许直接写 `knowledge_item_tags`
  - **回填是幂等的，不是靠一次性标记**：每条 UPDATE 都限定在目标列仍为 NULL 的行上——生产每次部署都重启一次，`init_db()` 就跑一次（#688 的教训）。`processed_at` 回填 `COALESCE(email_sent_at, created_at)` 且只填 `summarized` 行；`author` **不回填**（错的作者比空的更糟）
  - 内置的 `Read Later` 列表按 **`is_builtin` 而不是名字**判断存在：否则 Daniel 一改名，下次重启就又冒出一个 `Read Later`
  - `idx_episodes_processed_at` 建在 `core.py` 的迁移里而不是 `schema.sql`：schema 在**第 2 阶段**执行，那时旧库上 `ALTER TABLE`（第 3 阶段）还没跑，列还不存在，`CREATE INDEX` 会直接报错
- **元数据可手改（#937）**：详情页 ✎ Edit → 标题 / 作者 / 平台 / 发布日期 / 链接 / 标签，走 `PATCH /api/podcast/episodes/{id}`（body 只带改动的字段，空字符串 = 清空，缺席 = 不动）
  - 🔴 **AI 绝不覆盖手改过的值**：写进去的每一列都记进 `podcast_episodes.manual_fields`（JSON 数组），`database.is_manual(id, field)` 是所有 AI 路径写之前必须问的那一句。他看着原文，模型是猜的。已接的两处：`podcast._process_episode` 和 `regenerate_summary` 的占位标题替换（#781）——**哪怕手改后的标题看起来仍像占位符**也不许换
  - `update_episode_metadata(..., source='ai')` 写同样的列但**不认领**，且跳过已被认领的列；`source='user'` 才记 `manual_fields`
  - `published_at` 只收 `YYYY-MM-DD`，别的格式 400（同 #833 对 AI 返回值的规矩）：列表按这一列排序和筛选，"上周三"会让它永远排在错的位置
  - 未知字段**忽略而不是报错**：多一个键是前端的 bug，不该让它顺带毁掉同一次请求里的正常编辑。可编辑列的白名单在 `database.EDITABLE_EPISODE_FIELDS`——转录、摘要、状态是结果不是元数据
  - 标签存 `source='user'`，所以 #938 的重新打标签既删不掉它们、也不会被它们删掉；`tags` 键缺席 = 完全不动标签，`[]` = 清空手动标签
  - `shared.js` 的 `api()` 现在把服务端的 `detail` 带回错误信息里：`PATCH … → 400` 什么也没说，`published_at must be YYYY-MM-DD` 才说清了要改什么
- **AI 自动打标签（#938）**：`ai.extract_knowledge_tags(title, summary_de, existing_tags)` 一次便宜的 DeepSeek 调用产出 3–6 个德语主题标签，接在 `podcast._process_episode` 和 `regenerate_summary` 写库之后（`podcast.autotag_episode()`）
  - **只喂标题 + `summary_de`，不喂全文**：主题就在摘要里，为拿回六个德语名词而运几万字纯属白花钱（同 #833 只取正文前 3000 字）
  - **必须把库里已有的标签清单传进提示词并要求复用**：否则同一个主题的三篇文章会拿到 `Klimawandel`/`Klima`/`Klimapolitik` 三个标签各管三分之一，筛选栏就废了
  - **失败一律返回 `[]` 不抛异常**（同 `translate_title`/`extract_article_metadata` 的契约），`autotag_episode()` 外面再包一层 try：标签是已摘要素材之上的锦上添花，绝不能把成功的一集变成失败的
  - **只在还没有 AI 标签时打**，`force=True` 才重打（详情页 ↻ Retag / `POST .../retag`）：每次摘要都重打是花钱把同样六个词搅一遍，还会跟 Daniel 已经看过的列表打架
  - 解析时取**最外层方括号之间**的内容：既剥掉 markdown 围栏，也能从 `{"tags": [...]}` 这种包装里把数组捞出来——标签就在那儿，为包装丢掉答案很荒唐。单个标签超过 40 字符直接丢（那是模型在答别的问题，而且会毁掉列表行）
  - **标签管理界面是功能的一部分不是附加品**（顶栏 🏷 Tags）：提示词写得再小心，自动标签也一定会产出近义词（`KI` 和 `AI`），没有合并/删除的地方，标签词表会退化到没法用。**改名成已存在的名字 = 合并**
- **全文搜索（`database/search.py`，#939）**：搜标题 / 作者 / 转录 / 两份 AI 摘要 / **每种语言的 rendition**（#804）—— Daniel 记得的往往是转录中段的一句话，或者法语阅读版里的一个词
  - SQLite **FTS5** 虚拟表 `knowledge_fts(episode_id, field, lang, body)`，**一条素材多行**（每个字段一行），这样命中能说清"匹配在哪儿"
  - 🔴 **中文逐字入索引，查询时当短语**：`unicode61` 不切中文，整段会变成一个 token，什么都搜不到。**没用 jieba** 是有意的：分词器必须对查询和文档做出完全一致的切分（`生态` vs `生 态学`），一旦不一致匹配就静默消失；单字 + 短语搜索不会跟自己意见不合
  - 片段（snippet）显示前要**把逐字空格还原**（`_collapse_cjk`），否则读到的是拆开的汉字。CJK 类包含**标点和全角**，因为拆和合必须用同一套规则，否则会出现 `总结 。`
  - 命中标记用 `\x02`/`\x03` 两个**真实文本里不可能出现的哨兵**，前端**先整体转义再**替换成 `<mark>`：这些文本是 AI 写的或从网上抄的，永远不许它自带标记
  - **每条素材只出一行结果**：一个词通常同时出现在转录、两份摘要和两个 rendition 里，四行同一篇文章会把别的全挤出屏幕
  - **用户输入的查询绝不可能变成 FTS5 语法**：每个 token 都加引号变成短语前缀（`"klima"*`），再用 AND 连接。`AND`/`NEAR`/`"`/`*` 打进去就是搜索词，不是操作符也不是报错
  - **索引不用触发器**：写在 `schema.sql` 里的触发器，之后改这些列的人根本看不见它；而且两个数据源要解析 JSON，SQL 做不到。挂钩点是 `database.update_episode()` 里的 `_SEARCHABLE_COLUMNS` 判断（转录和摘要本来就都从这一个瓶颈过）、`save_knowledge_rendition()` / `delete_knowledge_renditions()`、以及 `update_episode_metadata()`（#937 的手改走的不是 `update_episode`）
  - 首次全量建索引在 `init_db()` 里，**用 `app_settings.knowledge_fts_built` 标记只跑一次**：它要读遍库里所有转录，而生产每次部署都重启一次（#688 的教训）
  - `knowledge_fts` 是虚拟表**没有外键**，所以删素材时必须显式删它的索引行，否则会一直返回已经不存在的素材
- **列表 / Read Later / 归档 / 左右滑动（#940）**：摄取和阅读是两个时刻——素材抓下来、摘要跑完，往往几天后才真去读。在此之前没有任何地方记录"这个我还想读"和"这个我读完了"
  - 内置 `Read Later` **可以改名但不能删**（`is_builtin`）：滑动手势没有它就无处可放，而且它是按 `is_builtin` 找的、不是按名字，所以改名不影响手势
  - 加入列表**幂等**；移除一个本来就不在里面的东西返回 **404 而不是假装成功**——否则界面会为一次没发生的改动弹出撤销条
  - **归档用 `podcast_episodes.archived_at` 一列，不建第五张表**："我读完了吗"是素材自身的属性，一个 JOIN 会挡在每一条列表查询前面
  - **滑动是纯原生 touch 事件**（本项目无构建步骤）：**必须先锁轴**（`_SWIPE_DECIDE`，横向位移明显大于纵向才算滑动），否则带一点横向抖动的纵向拖动会被当成滑动吃掉，列表区域就再也滚不动了。监听器**委托绑定且只绑一次**（`dataset.swipeBound`）——列表的 `innerHTML` 每次筛选都重建，逐行绑定要永远重绑
  - **桌面端悬停给出同样两个动作**（`.knowledge-hover-actions`）：没有触摸屏不等于没有这个功能
  - 动作是**乐观更新**（同 #692 的加星）+ **可撤销的提示条**：手机上误滑太容易发生，单向动作不可接受
- **china-kritisch 复选框（#731）**：摘要默认走便宜的 DeepSeek —— Daniel 的博客素材绝大多数不批评中国，没必要为它们付 OpenAI 的钱。少数确实批评中国的素材勾选后存 `podcast_episodes.china_critical=1`，摘要时把 DeepSeek 从候选模型里**彻底删掉**（不是排后面）：它对这类内容会悄悄弱化或拒答，而弱化后的摘要照样能解析出 `summary_de`，任何"解析失败就回退"的机制都永远不会触发
  - **免费的 NotebookLM 路径不受影响，照旧第一优先**：它是 Google 的，没理由审查这个话题，而且不花钱。勾选只改变它失败之后 API 兜底那一层选谁
  - **标记必须在粘贴那一刻打上**：摘要发生在之后独立的 `POST .../process` 调用里（甚至是 cron 里），那时已经没人在旁边说明这是什么素材
  - 三个入口（应用知识页的链接框/正文框、独立收藏页 `/save`）都有该复选框，**每次提交后自动复位**——粘性复选框会在之后所有素材上静默烧 GPT 的钱。请求字段可选且默认 false，所以不发这个字段的 iOS 快捷指令和邮件收件行为完全不变
- **`summary_de` 必须真的是德语（#904）**：提示词要求德语在先、中文翻译在后（#708），模型偶尔把两个键**都**写成中文。这种回答非空、能解析、照样通过"成功判定只看 `summary_de`"，然后被 `annotate_de_summary` 加上拼音、再被 `knowledge/rendition.py` 当德语原文翻成法语（谷歌翻译对中文输入基本原样返回）—— 法语阅读版于是变成一堆粘连拼音。现在按**字形**判定：`zh_annotate.cjk_ratio()` ≥ `NON_CHINESE_TEXT_MAX_CJK`（0.10）即视为不是德语。实测生产库分得很干净：正常德语摘要 ≤ 0.023（合法的中文注释如 `(bólínqiáng/柏林墙)` 占比极低），写错语言的 ≥ 0.225
  - **两层防线**：① `ai.summarize_podcast_transcript()` 的候选模型循环里判定失败 → 换下一个模型（NotebookLM 路径同理，返回 None 落到 API 链）；② `knowledge/rendition.get_or_create_rendition()` 发现存量坏数据时抛 `RenditionError` 并说明原因、**不写库** —— 页面显示可读的原因，不显示乱码。已有坏条目靠详情页 Regenerate summary 修
  - 判定原语（`cjk_ratio`）住在 `zh_annotate.py`（零项目内依赖，谁都能 import），`podcast._is_chinese_text`（#750/#772 判转录方向）改为调它 —— 同一个比值不许有第三份

- **按语言渲染摘要（#804）**：知识源全语言共享，**AI 摘要只生成一次**（`summary_de` 是主版本），其它语言的阅读版本是它的谷歌翻译 + 生词标注派生物，存 `knowledge_renditions(episode_id, lang)`，第一次打开时懒生成并缓存 —— 不为每种语言再花一次 AI 的钱。中文侧**完全不走这条路**（`summary_zh` 本来就是 AI 原生的，由 `zh_annotate` 标注），零回归
  - **翻译按 HTML 文本节点分块**（`knowledge/rendition.py._translate_html_strict`）：摘要是 `<p>`/`<b>` 标记的 HTML，整块丢给谷歌翻译会两头出错——免费端点超过约 5000 字直接拒绝，而且标签会被吃掉或挪位。所以只送文本节点、标签原样保留；行数对不上就逐节点重译
  - **失败绝不写库**：`translator.translate_strict()` 是为此新加的（`translate_zh` 的契约是"失败返回原文"，那在这里等于把德语原文冒充成法语存进库）。失败时详情页显示原因，不静默退回德语
  - **重新生成摘要会清空该素材的全部 rendition**，否则旧译文会留在库里和新摘要说两套话
  - **罗曼语的生词判定不做词干还原**（`annotate/romance.py`）：靠 `database.forms_lookup()` 精确匹配 `entry_forms` 里存好的全部变位/词形 —— 这正是 #803 要求加词时把变位表生成齐全的原因。判定 = 词形表 ∪ `known_words(lang)` ∪ 功能词表；标注每篇最多 40 个词，标签内的词（`<strong>` 里的 `strong`）必须跳过，否则会毁掉标记
  - `GET /api/podcast/episodes/{id}?lang=fr` 返回 `rendition`/`rendition_error`；`known-words` 三个接口都加了 `lang`（默认 `zh`）
- **`GET /api/podcast/episodes` 加 `?kind=` 过滤**，`POST /api/knowledge/add` 只负责入库，**不在请求里做转录/摘要**——前端拿到 `episode_id` 后照常调用既有的 `POST /api/podcast/episodes/{id}/process`，造卡侧（`routes/story.py` 的 `knowledge` 模式，见「故事生成」）几乎零改动就能吃到播客以外的素材
- **NotebookLM 的 `chat.ask` 有约 4900 字符的提示词上限（#1040）**：超过就返回空流，notebooklm-py 抛 `ChatResponseParseError("No parseable chunks ... wire format may have changed")` —— 这句错误信息**是误导的**，凭据、版本、wire format 都没问题，纯粹是提示词太长（生产上二分测得 4875 ✅ / 4921 ❌，且与内容无关，中性填充文本同样失败）。摘要提示词随 #631→#708→#781→#979 逐个 issue 长到 6009 字符（光指令部分就 4973），于是这条免费路径对**任何**素材都不可能成功，而降级链把它静默盖住了——每篇摘要都在白花 API 的钱。修法：`ai.build_podcast_summary_prompt(..., for_notebooklm=True)` 走精简分支，**不内联转录**（NotebookLM 路径里转录本来就已作为 source 上传，inline 一份是纯重复，也正是长度的大头），指令压到约 2200 字符，**JSON 契约与 API 分支一字不差**（`parse_podcast_summary_json` 两边共用）；API 分支一个字节不动。`podcast._NOTEBOOKLM_MAX_PROMPT_CHARS = 4500` 在**上传素材之前**先量长度，超了直接记日志返回 `None`，不再白跑一轮上传+索引。留这么大余量是因为真实上限可能按 token 计，中文提示词的字符阈值会低得多
- **YouTube 字幕在服务器上必须走 NotebookLM（#681）**：YouTube 整片封锁云服务商 IP，Contabo 的服务器调字幕 API 永远得到 `RequestBlocked`。而 `RequestBlocked`/`IpBlocked`/`PoTokenRequired`/`AgeRestricted` **全是 `CouldNotRetrieveTranscript` 的子类** —— 原来只 `except` 基类，于是"被 YouTube 拒绝"被静默写成 `no_transcript`，一个有 9833 字中文字幕的视频在界面上显示"没有字幕"。现在拒绝类异常必须在基类**之前**捕获（`_blocked_error_types()`），先转 `podcast.transcribe_url_via_notebooklm()`（`sources.add_url()` 自动识别 YouTube 链接，由 Google 自己去取，绕开我们的出口 IP，免费、不下音频），兜底也空则抛 `CaptionsUnavailable` → `status='error'` + 可读原因。**真没字幕的视频不进兜底**，仍走廉价的 `no_transcript`，不浪费几分钟的 NotebookLM 轮次
  - **代价**：NotebookLM 不能指定字幕语言，返回的是视频原声轨（那条视频拿回来的是英文 32633 字，不是本地能拿到的中文翻译轨 9833 字）。摘要提示词本来就容忍任意输入语言，所以功能通；要中文轨只能给字幕 API 配付费代理（`WebshareProxyConfig`），暂不做
- 新依赖 `youtube-transcript-api`、`trafilatura`（已在 `requirements.txt`）
- **一次性数据清理必须真的只跑一次（#688）**：`init_db()` 里 #497 那段"删除卡住的遗留 YouTube 行"按 `video_id` 是 11 位 + `status != 'summarized'` 判断，既没有一次性标记（每次启动都跑），又正好命中知识库摄取的视频 —— 生产 cron 每 2 分钟重启一次服务，于是每个新视频在 NotebookLM 转录完成前必被删除，界面上表现为"加完就消失"。现在两道保护：限定 `kind='podcast'` + `app_settings.purged_legacy_youtube_rows` 标记（标记写在"表已存在"迁移块之外，全新库首次启动也写）。**往 `init_db()` 里加任何 DELETE 之前，先想清楚它在第 100 次启动时会删掉什么**
- **Instagram Reel 摄取（`knowledge/instagram.py`，#750）**：`kind='video'`，`video_id` 存 Instagram 的短码（shortcode）。没有字幕 API 可用，`ingest_url()` 只存元数据（`yt-dlp --dump-json` 拿标题/作者/时长，标题缺失时退回 `description` 首行再退回短码），下载音频+转录都推迟到 `.../process`（`podcast._transcribe_instagram`）。**转录是降级链**（本仓库转录链一贯的风格，同 `fetch_transcript()`）：① `GROQ_API_KEY` 已配置 → Groq `whisper-large-v3-turbo`（$0.04/小时，约比 OpenAI 便宜 9 倍、快 10 倍）；② 否则/失败 → 已有的 `podcast._transcribe_via_whisper()`（OpenAI `whisper-1`，$0.006/分钟，一条 60 秒 Reel ≈ $0.006）；③ 都不行 → `status='no_transcript'`。`GROQ_API_KEY` 因此是**可选**的，不是本功能能否用的前提
  - **幻觉过滤两条转录路径都要过（`podcast._filter_whisper_hallucinations`）**：Reel 常是纯音乐无人声，Whisper 系模型会对着音乐编造整段文本。两条路径都请求 `response_format="verbose_json"` 拿到真正的分段元数据（`no_speech_prob`/`avg_logprob`）——OpenAI 这边为此把模型从播客路径默认的 `gpt-4o-mini-transcribe` 换成 `whisper-1`（前者不接受 `verbose_json`，只有 `whisper-1` 支持）。过滤三道：`no_speech_prob`/`avg_logprob` 超阈值的段落丢弃 → 同一段文本连续重复 ≥3 次判整条作废（比单看概率更强的信号）→ 剩余不足 20 词判 `no_transcript`。**绝不能把幻觉文本存进库假装成功**
  - **Instagram cookies 会过期**：下载失败时错误信息明说"可能是 cookies 过期"（`knowledge/instagram.py._yt_dlp_error_message`），这是 Daniel 唯一能看到的诊断线索（走 #749 的 Signal 回执通道）。一次性安装/cookies 导出步骤见 `scripts/README.md`
  - **短文本一度跳过 AI 摘要，现已撤销（#750 → #772）**：#750 曾给短转录（< 1000 词）加过一条零 AI 成本的路径（`_zero_cost_summary()`，靠 Google Translate 互译代替摘要）。Daniel 实际用过 Reel 之后明确改主意（2026-08-16）：**短素材也要和播客完全一致的详细 AI 摘要**。`SUMMARY_WORD_THRESHOLD`/`_zero_cost_summary()` 已删除——`_process_episode` 现在无条件调用 `summarize()`，长短素材走同一条路径。免费的全文翻译没有消失，只是搬到了下面的双语对照转录里
  - **`build_transcript_de()` 双向翻译，`zh` 槽永远放中文（#772）**：`transcript_zh`/`build_transcript_de()` 历史上假设 zh→de 单向；Reel 常是德语/英语音频，方向可能反过来。`podcast._is_chinese_text()`（CJK 字符占比 ≥0.2）判断转录语言：中文转录 → 照旧翻成德语（`_translate_segments_de`，行为与 #750 之前字节不差）；非中文转录 → 翻成中文（`_translate_segments(target="zh-CN")`）。**返回结构 `[{"zh","de"}]` 不变，约定是 `zh` 槽永远放中文那一侧、`de` 槽放非中文那一侧**——两个方向都成立，`_bilingual_transcript_html`（邮件）和 `static/app.js` 的详情页转录块因此不用关心谁是原文谁是译文，只管并排显示两栏。**不改列名、不建新表**——`transcript_zh` 存"任意语言源文本"是本仓库已有先例（同 `word_zh` 对法语存法语词形）

---

首页播客播放器入口（#1214）：已有听读轨道时，`openHomePodcast()` 直接加载轨道和已保存进度并打开现有全屏播放器，保持暂停，用户按一次 Play 才续播；同一节目已经加载时保留实时位置和播放状态。全屏字幕预览保存位置，进度请求失败明确报错，不当作零进度。尚无轨道时才进入原有详情/听读准备流程。

## 听力提示阶段（#1224）

- 阶段设置在 **Settings 页的「Stages」**（#1232 从复习卡片上搬走：卡片上只留滑块）：勾选启用阶段，用 ↑ / ↓ 调整顺序；至少保留一个启用阶段。设置页没有当前卡片，所以列出全部阶段；非中文卡片复习时自动跳过 HSK 阶段。
- 默认顺序：Show all → HSK 1–6 → New words only → Unsaved words → Hide all。
- HSK N 隐藏 N 级及以下，显示更高级和表外词；仅中文可用。`all_words` 返回每词的 `hsk`。
- #1244：HSK 提示使用 `all_words.hint_hsk`（旧响应回退 `hsk`）。完整词表等级优先；未收录的代词复数（他们等）、词表内动词加给/到/完/过/着/了，按基础词和尾字的最高等级估算。原始 `hsk` 不变，不按单字最低等级猜所有组合词，无法判断的表外词仍显示。已有句子读取时即生效，无需重新生成。
- **西语 CEFR 阶段（#1369）**：A1/A2/B1/B2（stage id 10–13，es 与 fr），规则同 HSK：CEFR N 隐藏 ≤N 级词。词级 `cefr` 由 `lexicon.cefr_from_rank()` 按词频排名近似（≤500 A1、≤1000 A2、≤2000 B1、≤4000 B2、≤8000 C1、其余 C2），取候选原形中最常用的那个；不是官方 CEFR 表。旧的已存阶段配置缺少的新阶段插在默认位置，不排到最后。Settings 的 Stages 列表只显示当前语言标签（`activeLang()`）的阶段（#1372）：中文 HSK、西语 CEFR；↑/↓ 跳过隐藏阶段，并且是**移动不是交换**，否则会顺带打乱另一种语言的顺序。非中文卡的目标遮挡走 `resolveTargetSurfaces()` + `card.word_forms`，否则变位形（ser → eres）永远露出来。
- Unsaved words 按 `word_id` 判断是否已收入词库；New words only 保留现有生词判断。所有阶段继续隐藏目标答案。
- 所有会遮挡文字的阶段默认保留目标词前一个词作为回忆提示；Stages 设置可关闭，浏览器用 `listenHintPreviousWord` 保存。
- 浏览器 `listenHintStages` 保存顺序及启用状态；`listenHintState` 保存稳定阶段 ID，兼容旧 0/1/2 默认值。取消默认阶段时使用第一个可用阶段；重新启用可恢复原默认。设置只在当前浏览器保存，且按语言分开（#1426）：`listenHintStages`、`listenHintState`、`listenHintPreviousWord` 三项都存为 `<key>:<lang>`；设置页用当前语言标签页，复习时用卡片语言。无后缀的旧键只作为回退读取（旧设置成为各语言的起始值），不再写入。

## 主界面主题（#1271）

主界面顶栏的 `System / Light / Dark` 原生选择器在所有视图和手机上可用，默认跟随系统。`static/theme.js` 在样式表之前同步执行，把 `localStorage.theme` 的选择解析为根元素 `data-theme` 和 `color-scheme`，避免首次渲染闪白；只有选择 `System` 时才响应系统配色变化。存储不可用时仍允许当前页面切换。

`style.css` 的深色语义变量覆盖背景、卡片、文字、表单、日历及提示色；图表和词汇状态保留原有可区分的色板。内嵌词典变量跟随主界面，独立 `/dict` 页面继续跟随系统。主题逻辑不依赖 `app.js`，行为测试运行 `node --test tests/theme.test.cjs`。

## 生词标注：代码做，不用 AI（`zh_annotate.py`，#638）

#631 靠提示词让模型标 `pinyin/汉字`，模型经常漏（德语总结里出现光秃秃的 `(浙江)`），中文总结更是一个都没标。所有材料仓库里都有，所以改成确定性代码，**零 AI 调用**：`static/hsk_levels.json`（4991 词的 HSK 1-6 表）+ `entries.word_zh`（Daniel 的词库）+ `jieba` + `pypinyin` + `translator.py`。

- **生词判定**：不在词库 **且**（HSK ≥ 5 **或** 根本不在 HSK 表里）
- **中文总结**（`annotate_zh_summary`）→ 行内 `词（pīnyīn - 德语释义）`，每词只标首次；只跳过单字词。**人名地名不再过滤（#961，2026-08-29 Daniel 改主意）**：`浙江`/`默克尔` 这类念不出来的专有名词和普通生词一样挡路，德语总结一侧本来就是这么做的
- **德语总结不再标注，反而要清干净（`strip_chinese_annotations`，#979，2026-08-30 Daniel 决定）**：德语摘要是他用来**读懂内容**的散文，`(Björn Höcke, déguóxuǎnzédǎngtúlíngēnzhōuzhǔxí/德国选择党图林根州主席)` 这种注释把它埋了。三处一起改：① 摘要提示词删掉「HSK5+ 标 `pinyin/汉字`」和「公司名补中文名」两条，改为明令 GERMAN ONLY；② `_annotate_summary` 不再碰 `summary_de`（`extract_new_words` 因此只扫 `summary_zh` —— 它本来就是德语摘要的全文翻译，词一个不少）；③ 原来的 `annotate_de_summary` 已删除
  - **清理挂在读路径 `database/podcast.py` 的 `_hydrate()` 上**（`get_episode` 和 `list_episodes` 共用的那一个瓶颈），所以**库里已有的全部摘要立刻干净**，不用重新生成——详情页、Kurzfassung（#971 从 `summary_de` 派生）、邮件、法语 rendition 一起受益。生成时不写库，是可逆的
  - **只删含 CJK 的括号组**，`(ca. 12:30)` 这类时间戳和普通德语括号原样保留；含中文的括号**整组删掉**（`(Björn Höcke, 拼音/汉字)` 里那个拉丁名字前面刚写过，留着是重复）
  - **`summary_zh` 一个字节不动**：那一侧的行内标注才是学习材料。搜索索引（#939）里仍是入库时的原文，所以搜得到已被剥掉的中文注释——无害，且随着摘要重新生成自然消失
- **透明组合过滤只用于中文总结**：HSK 表只有 4991 个词条，`十年`/`巨大变化`/`死掉` 这类普通组合全都"不在表里"，直接标会淹没真生词。规则是"表外词若每个字都是 HSK≤4 就跳过"，字的等级由**词表反推**（`_char_levels`：字出现在任何 HSK≤4 的词里就算基础字）——表里单字词只有 696 个，直接查单字覆盖太薄
- **接入点在 `podcast.summarize()` 的返回处**（`_annotate_summary`）：NotebookLM 和 API 两条摘要路径、`_process_episode` 和 `regenerate_summary` 两个调用方全都经过这里，标注后的文本才写库，邮件/Signal/详情页三处自然一致，也不会各自重跑谷歌翻译
- **全程吞异常**：HSK 表读不到、jieba 挂了、翻译超时，一律返回原文（翻译失败降级为只有拼音）。少个拼音是小事，为它丢掉整集摘要是荒唐的
- **`extract_new_words()`（#650）统一了详情页底部生词表格**：原来表格由 AI 在摘要提示词里自己挑词，会漏词、也会挑 Daniel 已学过的词。改成代码从 `summary_zh` + `summary_de` 扫描，和正文括号标注**同源同规则**，两者现在保证一一对应，不再各说各话
- **已认识词库 `known_words`（#710）**：Daniel 认识但从没进过词库的词。详情页生词表格的 **✓ Known** 按钮 → `POST /api/known-words`（`shared.js` 的 `markWordKnown()`），纯后台请求，行标灰不刷新页面。**判定入口只有 `zh_annotate._known_words()` 一处**：`word_zh_exists(words) | known_words_exists(words)` —— 行内标注和生词表格两处因此自动一致，别处不许再写第二份"已知"判定。**不建卡、不进队列**：这是"我认识了，别再给我看"，与加词恰好相反。已存库的摘要文本里的旧标注**不会**消失（生成时就写死了），变的是下一篇
- **基线词表 `annotate/baseline_*.txt`（#922）**：Daniel 进本系统之前就会的词——法语 CEFR A1-A2、中文 HSK 3.0 1-4。`annotate/baseline.py` 的 `baseline_words(lang)` 读文件（进程内缓存），并入 `zh_annotate._known_words()` 和 `annotate/romance.py` 的 `known`。同样**不建卡不进队列**，与 `known_words` 取并集，✓ Known 按钮行为不变
  - **放仓库文件不放 `known_words` 表**：① 离线同步只合并 `cards` + `review_log`，往服务器库灌 1.7 万行笔记本永远拿不到，文件随代码走；② 这是"某个等级的词表"这一静态语言学事实，不是 Daniel 逐词点出来的个人标记——后者才是 `known_words` 的语义；③ 生产库零写操作
  - **法语表必须存全部屈折形式**（13.8k 条，不是 1926 个词元）：罗曼语标注器精确匹配、零词干还原（#803），只存词元的话 `mangeons` 照样算生词。来源 FLELex（CC BY-NC-SA）取 A1/A2 词元 × Lexique 3.83（CC BY-SA）展开，配方写在文件头
  - **中文表和 `static/hsk_levels.json` 并存，不互相取代**：后者是**旧的 HSK 2.0** 表，1-4 级只有 1193 词（`KNOWN_HSK_MAX = 4`），而且还要供生词表格显示 `hsk` 列；基线表是 HSK 3.0（2021）1-4 级 3172 词，补上的是那 2100 词的缺口
  - 读不到文件降级为空集合（同 `stopwords()`），西班牙语暂无表，返回空集不报错

---

## 顶栏后台任务指示器（#821）

在故事加载页点「Continue in background」之后，主页看起来完全空闲，但 AI 调用、翻译、TTS 预加载还在跑一分钟；加词（约 30 秒）、知识库素材处理（可达十几分钟）同样是"提交完就没影了"。顶栏右侧的 ⚙ 徽标回答"现在服务器在干什么"，点开是明细列表。

- **`routes/tasks.py` 只做聚合，绝不新建第二套记账**：每个长任务都已经把进度写在某处（`ai._story_progress`、`tts._preload_progress`、`routes/imports._import_jobs`、`routes/podcast._PROCESSING_IDS`），平行的注册表迟早和它们漂移，然后开始撒谎 —— 与 #643 坚持单一加词管线是同一条道理
- **唯一例外是 Again 单句重生成**（`routes/review._spawn_again_regen`）：它此前没有任何记账，`tasks.register()`/`finish()` 就是补上的那个最小注册表。**别的地方不要用它** —— 除非同样确实没有自己的状态。`finish()` 必须写在 `finally:` 里，泄漏一条 = 一个永远转不完的任务
- **终态不是任务**：`_story_progress` 里 `done`/`error`/`idle` 的条目是留给加载页最后读一次的历史，聚合时必须滤掉；TTS 同理（`done >= total`）
- **单个采集器抛异常不许拖垮整个列表**：半份列表仍然告诉 Daniel 有东西在跑，500 什么都不告诉他。牌组/单集被删时标题回落成 id，不是报错
- **前端轮询是自适应的**（`static/app.js`）：有任务或面板打开时 3 秒，空闲时 15 秒 —— 每个打开的标签页都在轮询，闲置装机不该被打满。**请求失败不清空指示器**：请求掉了不等于活儿停了
- 无任务时整个按钮隐藏 —— 常驻的「0 tasks」只是噪音

## 复习收尾提醒（#701）

清空队列（0 open cards）后，被评为 Again 的卡片还留在学习步骤里（`1m 10m 1d 3d`）分批回来，Daniel 离开界面就无从知道它们什么时候到期。服务器 cron 每 5 分钟跑 `scripts/due_check.py` → `POST /api/review/due-notify-check`，条件成立时发一封邮件。

- **三条同时成立才发**（`database.due_notification_status()`）：`due_now > 0`（有已到期的 learning/relearn 卡）、`later_today == 0`（现在→明天日界点之间没有还在等的学习卡）、`other_due == 0`（new + review 到期卡已清零，即队列确实空过）
- **`later_today == 0` 是这个功能的全部意义**：第一张卡回来就通知，等于把 Daniel 叫回去做两张卡再干等十分钟，那还不如不提醒
- **1d/3d 步骤的卡刻意不参与判断**：它们到期在明天日界之后，属于别的一天；等它们就永远发不出去
- **计数复用 `count_due_all_decks()`**，不手写 COUNT(*)：新卡每日上限、锁定的未来 Daily 牌组、禁用的 reading 类别它都处理过了，自己写一份迟早和界面角标说两套话
- **"明天日界点"必须算成完整 ISO datetime**（`get_day_cutoff_hour()`）：`cards.due` 对 learning 卡存的是 datetime，拿日期字符串比会把凌晨 0–5 点的卡算成明天
- **每个 Anki 日最多一封**，标记存 `app_settings.due_notify_last_day`；`?force=true` 只跳过去重，条件不成立照样不发
- **SMTP 未配置 = 跳过不是失败，且此时不写标记** —— 否则等配置好了当天再也收不到
- 发信走 `podcast.send_mail()`（从 `send_email()` 抽出的通用函数，播客/知识库通知与本提醒共用一份 SMTP 逻辑）

---

## AI 词典页 `/dict`（#746）

Daniel 长期把 DeepSeek 聊天当中文词典用，再手工把结果复制进加词框。这个页面把词典搬进应用：输入德语/英语/中文的词、词组或句子 → AI 返回**结构化**查词结果 → 每个候选译法旁边一个 `★` 按钮直接加进 ★ List。**单轮问答，不做追问**（Daniel 明确说他从不追问，查完直接输下一个）。

- **结构化 JSON 而非自由 Markdown**：这是整个功能成立的前提——只有结构化才能让选项变成可点的按钮。契约见 `ai.DICTIONARY_PROMPT` 里嵌的示例（`headline`/`kind`/`sentence`/`groups[].options[]`）
- **提示词移植自 `de-zh-bot` 技能**（`ai.DICTIONARY_PROMPT`）：中文输入**直接给全部义项、不给选择**；德/英输入一律先分析 + `a/b/c` 选项（**不用数字**）+ 明确推荐、**倾向口语**（Daniel 反复强调的偏好）；整句先整句翻译再逐词拆解，每个成分单独可加词；解释语言德语，单词可附法语
- **加词仍走 `/api/add-word-ai`**（`shared.js` 的 `addWordViaAi()`）：`★` 之后照常花 30 秒生成完整词条（例句/汉字分解/量词/同义反义词齐全）。词典**不得**成为第二条加词管线（#643），哪怕它手里已经有译文——省下的那一次调用换来的是内容简陋、与其它词条不一致的条目
- **解析失败不写库**：`ai.dictionary_lookup()` 解析不出 JSON 或缺 `groups`/`zh` 就抛 `ValueError` → 500 带原始回复前 500 字。空壳词典条目比报错更糟
- **流式输出（#1381）**：模型要写 300–500 token 的 JSON，原来整段写完前端才渲染，等 4–14 秒。现在 `/dict` 页和顶栏搜索弹窗走 `POST /api/dict/lookup-stream`（`ai._stream_api` 逐段 yield，记账与 `_call_api` 一致）。必须是 `text/event-stream`：GZip 中间件和 Caddy 对这个类型不缓冲，别改成别的 media type。事件 `delta` → `done`（带已存库的 record）或 `error`；**全文收齐后才 `ai.parse_dictionary_response()` 校验并存库**，校验失败只发 `error`、什么都不写（Repeat 的旧答案原样保留）。前端 `shared.js` 的 `parsePartialJson()` 容错解析半截 JSON，`dictLookupStream()` 每帧最多回调一次 `onPartial`；渲染用 `renderDictResult(..., {pending:true})`，此时**不显示 ★ 和 ↻ Repeat**——半截的 `zh` 绝不能被加进词表。`/api/dict/lookup` 非流式端点保留
- **↻ Repeat 按钮（#777）**：结果标题行右侧，用**同样的 query 原样再问一次**（AI 有随机性，多半会换个说法）。`POST /api/dict/lookup` 的可选 `replace_id` 让这次结果 **UPDATE 覆盖那一行**而不是新增 —— 重查的语义是"刚才那个答案不好"，不是"两个都留着"。三条规矩：① `replace_id` 指向不存在的行 → 404，绝不静默降级成新增；② 解析失败（`ValueError`）时什么都不写，**旧的好答案原样保留** —— 一次失败的重试不能毁掉它本想改进的东西；③ 覆盖时 `query`/`lang` 不动，只换答案，`created_at` 刷新（历史仍按"最后回答时间"排序）。从历史里点开的旧记录同样能 Repeat
- **`dict_queries.headline` 是反范式的一列**：历史列表不该为了显示一行标题去解析 50 份 `result_json`
- **`lang` 目前只支持 `zh`**，传别的值返回 400——拿中文提示词去答法语请求会静默生成一个**看起来合理但错误**的词条（同 #726 在加词侧的教训）
- **页面不加载 `app.js`**（同 `/add` #668、`/save` #681）；`?q=` 打开即查询，随后 `history.replaceState` 抹掉参数——否则刷新或 iOS 恢复标签页会静默再花一次 AI 钱（#686 踩过）
- AI 返回的文本一律 `textContent`/`createElement` 渲染，全页无 `innerHTML` 拼接

---

## Mac 快捷窗口与词典聊天（#1510）

- `mac/` 里是原生 Mac 应用（用 `mac/install.sh` 构建安装）：全局快捷键弹出浮动面板，面板里是 WKWebView，加载服务器的 `/quick`；该应用不含任何词典逻辑
- 🔴 **改完 Mac 应用（`mac/` 或 `static/quick.html`）就直接重启它**，不等 Daniel 说（2026-11-14 他明确要求）：改了 `mac/` → 合并后跑 `bash mac/install.sh`（构建+退出旧版+启动）；只改了 `quick.html` → 等部署上线后 `pkill -x biangbiang-quick; open "/Applications/Biangbiang Quick.app"`（页面只在启动时加载）。两者都要在沙箱外执行
- 面板位置（#1528/#1532）：下边缘默认在屏幕高度 1/8（12.5%）处，向上生长，最高到距顶部 12.5%；新问题锚定在消息区顶部，回答从头可读；页面逐个测固定部分上报自然高度（#1526）
- **位置和大小由 Daniel 在菜单「Fenster…」里自己改（#1534）**：`PanelSettings`（`QuickPanel.swift`）读 `UserDefaults` 的 `panelBottomPercent`/`panelTopPercent`/`panelWidth`/`panelMaxHeight`，空 = 默认，下次打开生效。拖动上边缘同样写 `panelWidth`/`panelMaxHeight`。**他要换数值时提醒他用这个菜单，不必改代码**
- `/quick`（`static/quick.html`，不加载 `app.js`）是小型多轮聊天：输入框固定在底部、回答在上方、面板向上生长；语言 zh/es/fr 存 `localStorage.quickLang`；「Neu」清空对话
- 语言下拉菜单（#1649）收起时只显示当前语言；输入框中的 Tab 可继续切换语言。
- **每次打开都是新对话（#1543）**：`show()` 先调 `window.quickNewChat()` 清空、回调里再显示（避免旧对话闪一下）；菜单勾选项「Beim Öffnen neuer Chat」（`UserDefaults` `newChatOnOpen`，默认开）可关掉
- **聊天历史（#1584）**：每轮成功后前端把整段对话 PUT 到 `quick_chats` 表（前端持有 turns、服务器只存）；顶栏「Verlauf」/⌘Y 打开列表，点开恢复并可继续聊；恢复时不重跑加词（只显示 `★ 词`）；保存失败只在 `#err` 提示，不打断聊天
- **恢复上个聊天与回复时输入（#1631）**：输入框内 Shift+Tab 恢复刚离开的对话及草稿；页面重载后从服务器历史恢复最近的一条其他对话。「Neu」仍开启新聊天。回复生成期间可编辑下一问，上一轮结束后再发送；请求失败保留下一问的草稿。
- `POST /api/dict/chat` 本身仍无状态，客户端每轮发整段历史（服务端只取最后 20 条），助手那一轮的 content 用返回的 `history_text`
- `ai.dictionary_chat()` 不用 system 角色：规则 + 转写全放在唯一一条 user 消息里；输出 JSON `{reply, entry|null, add[]}`，`entry` 与 /lookup 的词典契约完全一致，复用同一个校验函数
- `add` 只在 Daniel 明确说「添加/speicher」时才填；页面对每个词自动走 `addWordViaAi(word,'list')`（仍是唯一加词入口，#643）
- **一词一条目**：一个词不许在结果里变成两个可加入的选项。提示词要求只给一个 group/option，`de` 紧凑列全部义项，可选数组 `senses[]`（每义项 de + 例句）；前端 `_dictOption` 渲染编号义项列表
- 安全网 `ai._merge_duplicate_options()`（lookup、stream、chat 的解析路径都会跑）：按 `zh`（strip+casefold）去重，重复项并入第一个选项的 `senses`，空 group 删除，不动 `sentence`
- 组成词安全网（#1734）：德/英输入、kind 为 phrase/sentence、却只有一个组且选项是多词时，`ai.ensure_components()` 再发一次小调用（purpose `dictionary_components`）只要组成词的组并追加；失败只记 warning、原结果不变；lookup/lookup-stream/chat/chat-stream 都在存库前调用。提示词里的 JSON 示例本身也改成「整体 + 组成词」——模型照抄示例，原来的单组示例正是 #1684/#1725 的规则不生效的原因。
- 原生面板通过 `window.webkit.messageHandlers.quick` 收 `{type:"height"}` / `{type:"close"}`；原生侧可调 `window.quickFocus()`
- 测试见 `tests/test_dict_chat.py`

## 知识条目的「全文」视图（#972）

- **复制原语言全文（#1247）**：知识详情顶部的 `Copy Transcript in Original Language` 直接复制 `transcript_zh` 保存的原文，独立于当前阅读语言、摘要/全文标签和 `transcript_de` 翻译。原文为空时隐藏。下方原有复制按钮有双语段落时标为 `(bilingual)`，否则标为 `(original language)`；共用剪贴板成功提示与 HTTP 回退。

详情页两个标签：**Summary**（AI 摘要，原样不变）/ **Full text**——未删节的原文，翻成正在读的语言、同样标注生词。FAZ 通讯是主场景（每天一篇），其它素材也能用。

- **复用 `rendition.render_html()`，不新建管线**：一页书（#836）、一篇摘要（#804）、一份全文按同一套规则翻译+标注。差别只在输入准备
- **纯文本要先转义再包 `<p>`**（`text_to_paragraph_html()`）：`render_html` 只把**文本节点**送去翻译，所以文字必须待在标签里；源文里的 `<` 不转义就会变成标签边界，后面整段被当标记吞掉（同 `books/paginate.py`）。单个换行是 `<br>`（通讯是硬折行的），空行才分段
- **源语言要判定**（`_source_lang_of`，`cjk_ratio ≥ 0.2`）：`transcript_zh` 存的是「任意语言的源文本」（#772），通讯是德语、中文播客的转录是中文。判错不是小事——拿 de→zh 去翻一段本来就是中文的文本，谷歌基本原样返回，**看起来像翻译成功了**
- **zh 必须允许**：摘要那边 `get_or_create_rendition()` 拒绝 zh（`summary_zh` 是 AI 原生的），全文**没有** AI 原生的中文版
- **生成时机（Daniel 2026-08-29 定）**：`kind='newsletter'` 在处理时顺带生成（早上打开就能读）；**其余一律点了才生成**——播客转录是一小时的话，多数条目他只看摘要。`GET .../fulltext` **永不生成**，只有 POST 会
- **通讯的全文生成失败不能让整条素材失败**（`podcast._maybe_prepare_fulltext` 吞异常）：同 `summary_zh`（#708），全文是增量，不是成功判定的一部分
- **失败不写库**（`RenditionError`）：宁可显示原因，不把德语顶着中文的名字存进去
- **新建 `knowledge_fulltexts` 表，不给 `knowledge_renditions` 加 `kind` 列**：后者带 `UNIQUE(episode_id, lang)`，要在同一张表里放摘要版和全文版就得放宽这个约束，而 SQLite 改不了约束——只能重建表并迁移生产库。`book_renditions` 已经是「同结构不同归属」的先例（#836）
- **生词表跟着当前视图走**：读全文却给你摘要的生词，等于把两篇文章的词并排放
- 重新生成摘要**不清**全文缓存：全文来自转录，跟摘要无关
- 测试见 `tests/test_knowledge_fulltext.py`

## 信箱（Mailbox，#960）

Daniel 用他的 Gmail 地址订阅各种邮件通讯，但**不希望全部自动处理**。Knowledge 顶栏的 `📬 Inbox`（#988 之前是主页的独立视图）列出 Gmail 收件箱里的所有邮件，他挑想读的点「Process」，才走摘要管线——跟播客单集的 process 按钮同一个心智模型。

- **手动点「处理」本身就是那道防线**：`KNOWLEDGE_MAIL_ALLOWED_SENDERS` 因此退役（见环境变量表）。自动处理只认 `mail_senders.auto_process`——Daniel 在每行的 ⚡ 按钮上逐个发件人打开的开关。**最关键的性质原样继承：开关一个都没开 = 谁都不处理，绝不是「门读不出来所以全处理」**
- **默认只看本周（#968）**：收件箱和发件人扫描都带时间范围，转成 IMAP 的 `SINCE dd-Mon-yyyy` 交给服务器过滤（实测：本周 22 封 / 8 个发件人，4 周 48 封，全部 1600 封）。`week` 是**日历周（周一起）**不是滑动 7 天——问的是「这周有什么」，而且滑动窗口会让答案一天之内不停变。界面可切 4 weeks / All：默认满足需求，但上个月的邮件不能变得**够不着**，那会逼他回 Gmail 网页版，等于这个功能白做。`SINCE` 的月份缩写必须手写英文表，`strftime("%b")` 会按 locale 变
- **删除邮件 = `UID MOVE` 到 `[Gmail]/Trash`（#968）**，30 天内可在 Gmail 恢复；**不做 expunge**——一次误点必须还有救。**这是本模块唯一会写邮箱的操作**，所以 `_connection()` 默认 `readonly=True`，只有删除那条路径传 `readonly=False`，有测试逐个函数守着
- **屏蔽发件人（#968）**：`mail_senders.blocked`。屏蔽的发件人不出现在收件箱列表（列表返回 `hidden` 计数，页面说明少了几封，否则只是看起来短），也永远不会被自动处理——**`auto_mail_senders()` 里必须一并排除**，两处判断只改一处就等于屏蔽了还在每天花钱。**屏蔽会清掉自动开关**：「已订阅 + 已屏蔽」是矛盾状态，让它在库里可表达，迟早要有人解释哪个赢；反过来订阅一个被屏蔽的发件人则自动解除屏蔽。屏蔽的发件人仍列在发件人视图里（排最后），否则再也解不开
- **「删除发件人」删的是设置那一行，不删任何邮件**：邮件列表是实时 IMAP 视图，库里根本没有邮件可删。界面上两个动作的措辞必须分得开——都叫「删除」就一定会误点
- **列表是实时 IMAP 视图，不是镜像**：库里不存任何邮件。`list_inbox()` 用 `UID SEARCH` + `BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE MESSAGE-ID)]` 只取信封，连接是 `SELECT ... readonly=True`——**这条连接想改标志位都改不了**。1600 封的私人收件箱每次翻页都重取，正文一个字节都不下载，除非他按了 Process
- **必须用 UID，不能用序号**：序号会随邮箱变动漂移，网页把 id 传回来时就会处理到另一封邮件。`uidvalidity` 对不上直接报错让他刷新，**不拿过期 UID 猜**
- **「已处理」标记存 `podcast_episodes.mail_message_id`**：`ingest_text()` 的去重键是**正文哈希**，算它得先下载正文——而列表恰恰不下载。Message-ID 就在已有的信封里。正文哈希去重**保留**作第二道防线（同一封通讯从 Signal 粘过一次照样认得出来）。#960 之前入库的邮件没有这个标记，所以列表上仍显示「Process」；点下去会命中正文哈希去重返回 `already_exists`，不会二次付费
- **分支顺序只有一份**：`route_message()`（通讯 → URL → 正文 → 跳过）由 cron 和手动按钮共用。入库函数本来就是共用的，会漂移的恰恰是分支顺序
- **摘要交给既有的 `routes.podcast.process_episode()`**：入库同步做（要拿 `episode_id` 给界面跳转），慢的部分走它——409 重复提交保护和 #821 顶栏任务指示器因此白拿，也不必再写一份进度记账
- **发件人视图（#965，#988 起是 Knowledge → 📡 Subscriptions → 📰 Newsletters）**：把整箱按发件人聚合（实测 1600 封 → 145 个发件人），每行可一键订阅=打开该发件人的自动开关——和收件箱里每行的 ⚡ 是**同一个开关**，两个视图不能各说各话
  - **聚合用一条 `UID FETCH 1:* (BODY.PEEK[HEADER.FIELDS (FROM DATE)])`**：IMAP 不能按发件人分组，但整箱信头可以一次往返取回。照列表页那样逐封 FETCH 在这里就是 1600 次往返
  - **必须缓存（TTL 5 分钟）+ ⟳ 强制刷新**：整箱扫描比翻一页贵得多，而发件人构成几分钟内不会变。**缓存只存聚合结果**（地址/显示名/封数/最近日期），主题和正文一律不进——同上一条，邮件不进服务器
  - **订阅状态不走缓存**：开关存在库里，订阅完必须立刻显示，不能等缓存过期
  - **已订阅但本次扫描没见到的发件人仍要列出**（封数 0）：邮件都归档掉的发件人，只列"扫描中见到的"就再也退订不了了
  - **订阅只对以后的邮件生效，不回溯**：cron 处理的是新到的未读邮件。补处理历史可能是几十封、每封一次付费 AI 调用——界面上写明了这一点
- 搜索交给 IMAP 服务器做（`OR FROM x SUBJECT x`）：客户端过滤等于把整箱信头下载下来再扔掉
- 测试见 `tests/test_mailbox_view.py`

## 书籍阅读器（#836）

上传一本德语/英语的 EPUB 或 PDF，用正在学的语言逐页阅读：每页翻译成目标语言，HSK 4 以上、又不在词库里的词就地标上 `词（pīnyīn - 德语释义）`——和知识库素材一模一样的读法。界面在主页 `📚 Books`。

Daniel 2026-08-21 定的三件事：**源书是德/英原版**（不是上传中文书只做标注）、**「一页」是定长字数块**（EPUB 根本没有页码）、**翻译走谷歌翻译**（免费；AI 翻译是以后的事）。

- **不新建管线，复用知识库那条**：`knowledge/rendition.py` 抽出 `render_html(html, lang, source)` —— 翻译（`_translate_html_strict`，按文本节点分块、标签原样保留、行数对不上就逐节点重译）+ `annotate.annotate_summary()`。`get_or_create_rendition()` 现在只是它的一层薄封装，知识库行为零变化。**一页书和一篇摘要因此按同一套规则标注**，理由同 #643 的单一加词入口
- **切页只在上传时做一次**（`books/paginate.py`）：约 1200 字一页，**只在段落边界切**，输出 `<p>` HTML —— 这正是翻译器吃的格式，源文里的 `<` 必须转义。重切会让所有已缓存的 rendition 和阅读进度整体错位，所以代码里根本没有「重新切页」这条路
- **PDF 的真实页码存 `book_pages.ref_label`**（EPUB 存章节标题），显示在页码旁边：读者要找的「PDF 第 214 页」还在，只是不再是翻页单位
- **抽不出正文必须报错，不能存一本空书**：扫描版 PDF（无文字层，本功能不做 OCR）、DRM 的 EPUB 一律抛 `BookExtractionError`，前端把服务端给的原因原样显示 —— 同 `knowledge/article.py` 200 字下限那条教训
- **EPUB 用标准库解析**（`zipfile` + `xml.etree` 走 container.xml → OPF → spine），不加 `ebooklib`/`beautifulsoup4`；也**不用 `trafilatura`** —— 它是为「在嘈杂网页里找出唯一一篇文章」调的，对干净的书籍 XHTML 会连章节标题和短段落一起丢掉
- **翻译失败绝不写库**：`render_html` 抛 `RenditionError` → 接口 502 带原因。半页德语顶着中文的名字存进去，读者要读到一半才发现
- **四张表**（`schema.sql`）：`books` / `book_pages`（源文）/ `book_renditions`（某页某语言的译文+标注，结构与 `knowledge_renditions` 有意一致）/ `book_progress`（**按 (书, 语言) 各记一份进度** —— 同一本书用中文读和用法语读是两条独立的进度线）
- **前端预取下一页**（`static/app.js` 的 `_prefetchBookPage`）：谷歌翻译免费，唯一挡在阅读前面的就是这几秒等待。←/→ 翻页；页码输入框可跳页
- **生词表格是和知识库详情页共用的组件**（`setWordTable()` / `wordTableHtml()` / `doWordTableAdd()` / `doWordTableKnown()`）：原来那套 `doPodcastAddWord`/`doPodcastKnownWord` 已改名泛化，**不复制第二份** —— 否则下次修加词的坑只会修好其中一处
- **语言下拉用 `GET /api/langs?available=1`**（全部已注册语言，不是「在用语言」）：同 `/add`、`/dict` 的理由 —— 一门还没建牌组的语言，按「在用」过滤就永远读不了第一本书
- **上传原件放 `data/books/`，不进离线同步**；上传解析走后台线程 + `job_id` 轮询，并由 `routes/tasks.py` 的 `_book_tasks` 采集器（读上传 job 已有的状态，不新建记账）出现在顶栏任务指示器里
- 测试见 `tests/test_books.py`

---

## 听读模式与音频播放器（#1047 → #1081）

一边听一边看，当前句子跟着声音高亮，点词能查释义、能加进 ★ List——把「听」和「读生词」变成同一件事。素材来源：知识库的任意素材、书籍的每一页、播客单集、上传或从 YouTube 摄取的有声书。

### 唯一的数据结构：cue

一条**轨道**（`audio_tracks`）= 一个 mp3 + 一串 cue，cue 就是 `{start_ms, end_ms, text, char_start, char_end}`——和 SRT 是同一样东西。

- **主键 `(owner_kind, owner_id, lang, variant)`**：`variant` 不可省，同一条素材的摘要和全文是两段不同的音频
- 🔴 **`char_start`/`char_end` 是在源文本里的字符区间，不是可选的**：字幕要和阅读模式一样可点词，而标注过的 HTML 存在 rendition 里、不在这张表里。前端把标注 HTML 按字符区间切开——**重新拿文本去匹配会在有标注、有重复句子的地方错位**
- `source_text` 存的正是那份「cue 的偏移所指向的」文本（#1049）。从 cue 反推**不等价**：cue 之间被丢弃的内容会凭空消失

### 四条时间轴路径，一个入口

`audio.build_track()` 按手里有什么分派：

| 手里有 | 路径 | 精度 | 成本 |
|---|---|---|---|
| 只有文本 | `tts_track.py`：edge-tts + WordBoundary | **词级** | 免费 |
| 音频 + 正确文本 | `anchored.py`：ASR 给时间轴、已有文本给文字，`difflib` 对齐 | 句级 | 见下 |
| 只有音频 | `asr_cloud.py`：OpenAI `whisper-1` / Groq turbo | 句级 | $0.36 / $0.04 每小时 |
| 只有音频、要免费 | `asr_local.py`：本地 whisper.cpp | 句级 | 免费但很慢 |

- **词级时间轴是 edge-tts 白送的**：`Communicate.stream()` 的 WordBoundary 事件带每个词的 offset/duration。必须用 `.stream()` 而不是 `.save()`——后者拿不到事件，这也是本模块没有复用 `tts.py` 的唯一原因
- **anchored 的价值是「文字是给定的正确答案」**：ASR 把「浙江」听成「折江」不影响输出，那份糙文字整个被丢掉、只留时间戳。**因此这条路上该用小模型**（`WHISPER_CPP_MODEL_FAST`，默认 `base`）——反正文字要被替换掉
- 🔴 `difflib.SequenceMatcher` **必须 `autojunk=False`**：默认启发式把长序列里出现超过 1% 的字符当「垃圾」忽略，而中文常用字远超这个比例。不关掉，中文对齐会莫名其妙地烂**且没有任何报错**
- **匹配不上的句子直接丢弃**，绝不拿相邻句子的时间糊上去
- 原计划的 `aeneas` 强制对齐**已放弃**：2026-09-05 实测在 Python 3.14 上装不上（三种装法全失败），且需要系统级 `espeak`。一个八年没更新的依赖不该进这里——**别再提议它**

### 长音频推翻了几条为短片段写的假设

都是实测踩出来的（一本 107 分钟的书连挂两轮，白烧十四小时 CPU）：

- 🔴 **幻觉过滤的「整条作废」只对短片段成立**（#1090）：`podcast._filter_whisper_segments` 的第 3 道检查是「同一段文本连续重复 ≥3 次 → 整条转录作废」，注释里的理由是「模型在**这么短的片段**里胡编，别处也不可信」。107 分钟的音频里出现一小段重复（静音、音乐、翻页停顿）几乎必然发生。现在按 `total_seconds` 分岔：< 300 秒保持原行为（Reel 场景一字不变，有回归测试），更长只丢那一段重复
- **本地 whisper.cpp 在这台机器上不实用**：4 核 EPYC 无 GPU，`large-v3-q5_0` 约比实时**慢 4–6 倍**（107 分钟音频要 7–10 小时），`medium-q5_0` 约 4.6 倍。同样一本书 OpenAI `whisper-1` **6 分钟、$0.64**。本地那条留着当免费兜底，不是默认
- **超时不能写死**（#1076 未做）：`asr_local._TIMEOUT_SECONDS` 是常数 6 小时，对 3 分钟的 Reel 等于没有上限，对 10 小时的书必被判死
- **跑几小时的任务必须有进度**（#1076 未做）：whisper.cpp 一直在往 stdout 写进度，我们重定向到临时文件后再没人看过，于是跑满六小时才知道不行

### 音频费用开关（#1275）

`app_settings.openai_audio_enabled=0` 禁止本项目所有 OpenAI 音频转录入口（播客/Instagram Whisper、听读 cloud ASR），显式选择 OpenAI 或已有密钥也不能绕过；每块发送前重新检查。`app_settings.auto_listen_enabled=0` 关闭订阅播客处理后的自动听读准备，防止已有 NotebookLM 转录又调用付费 ASR 获取时间轴。缺省值均为 `1`，保留其他安装的原行为；手动听读仍受 OpenAI 音频开关限制。

2026-10-18 生产设置：两个开关均为 `0`；`podcast_config.transcriber=notebooklm`、`whisper_fallback=0`，NotebookLM 失败不会调用听悟/OpenAI。仅声动早咖啡保留自动处理；Lage der Nation 与 F.A.Z. Frühdenker 自动处理已关闭。摘要优先免费 NotebookLM，文字翻译优先免费 Google，付费文字路径仍用 `gpt-6-luna`：当日官方标准输入/输出价格为 $0.10/$0.50 每百万 token，低于 DeepSeek Flash 非高峰未缓存输入/输出 $0.15/$0.60（高峰 $0.30/$1.20）；缓存命中比例可能改变比较。价格来源：https://developers.openai.com/api/docs/models/gpt-6-luna 与 https://api-docs.deepseek.com/quick_start/pricing/ 。

### 闲时队列（#1053）

本地转录排进 `audio_jobs`，`scripts/audio_worker.py` 每 5 分钟一轮，四道闸门：没有任务 / 30 分钟内有人操作 / 落在早晨预生成窗口（05:30–09:30，按进程时区，默认德国时间）/ 上一轮还在跑（PID 锁——8 GB 内存放不下两个 whisper）。

- 🔴 **判断「他在用」只算带会话 Cookie 的请求**（#1071）：`due_check.py`/`podcast_check.py` 这两个 cron 是**走 HTTP 打自己 API** 的，5 分钟一次的心跳曾让这道闸门**永远开不了**，而日志上写着「1 分钟前还有动作」，看起来完全正常。修法不是把这两个路径加进黑名单（下一个 HTTP cron 会原样带回来），而是改判**谁在发请求**：浏览器带 Cookie，脚本走 Basic Auth。前端轮询端点的排除名单同时保留
- **被打断标回 `pending` 不标 `error`**（`AudioTrackAborted`）：转录幂等，重来不花钱；记成 error 的话，他每次坐到电脑前都会把当时正在跑的那条永久判死
- **他主动点的不进这个队列**：播客的 🎧 Listen（#1074）起后台线程**立刻做**——他是点了才等的，让他等到半夜违背这个按钮的意义。规则是「主动点的立刻做，上传的长有声书排队等闲时」

### 播放器（#1081 及其子议题）

- **播放状态是应用级单例，不是页面的一部分**（#1082）：离开详情页只清掉和 DOM 绑定的高亮映射，**音频照常在放**；底部常驻迷你播放器，点标题回到听读界面
- 🔴 **仍然只有一个 `<audio>` 元素**（#606 手势解锁过的那个）。多建一个，iOS 上就前功尽弃
- **看别的素材时不静默抢占**：显示「▶ 改播这条」，而不是把共享元素从正在播的那条手里夺走
- **抢占必须可恢复**：复习朗读/分块朗读/整篇故事播放都经过 `_stopSharedPlayback()` 这个唯一瓶颈，它在抢占前保存位置和进度并标记为**暂停**。绝不能出现「复习完一张卡，正在听的书没了」
- **锁屏/耳机走 Media Session API**（#1083）：`setPositionState` **必须带 `playbackRate`**，否则 1.5× 听的时候进度条走不对；**队列做出来之前不注册 `previoustrack`/`nexttrack`**——按下去没反应的按钮比没有更糟
- **速度走浏览器的 `playbackRate`**（0.5–2×），不用 edge-tts 的 `rate`：后者会让同一段文字按每个速度各存一份 mp3
- **上一句/下一句是播放动作**（#1230）：无论普通模式还是逐句暂停模式，点击后都从目标句立即播放；秒数前进/后退控件暂时用 `hidden` 隐藏，底层能力保留给未来设置
- **进度存 `audio_progress`**（#1078），主键与 `audio_tracks` 对齐。🔴 **绝不在 `timeupdate` 里写库**（每秒约 4 次），节流到 10 秒 + `pause`/`ended`/`visibilitychange`/`beforeunload`；`beforeunload` 必须用 `sendBeacon`（`fetch` 会被取消）。**保存失败只 `console.warn` 不打断播放**——这是「失败绝不静默」的一个刻意例外

- **词典小窗口优先处理 Escape**（#1220）：词语操作窗口在 capture 阶段关闭自身并停止事件传播；再按一次 Escape 才退出全屏播放器。两种词语窗口共用此行为，关闭时同步移除 capture 监听器。

### 有声书的三个入口

`kind='audiobook'`（该列**没有 CHECK 约束**，加值不需要迁移，同 #925 的 `newsletter`）：

- **上传音频**（#1068，最稳）：`.mp3/.m4a/.wav`，2 GB 上限。🔴 **分块读写 + 同一遍算 sha256**，绝不整个读进内存（服务器只有 7.8 GB）；哈希即去重键，同一文件传两次不会重复占磁盘、也不会重复排一次几小时的转录
- **粘 YouTube 链接**（#1054）：⚠️ **服务器的机房 IP 被 YouTube 拦**，带 cookies 也只返回 storyboard 格式，**一个音频流都不给**（2026-09-05/09-06 两次实测）。代码是好的、对别的站点有效，但 YouTube 实际走不通——**在本机下载再上传**才是可行路径
- **播客一键听读**（#1074）：`audio_url` 是 RSS 直链、`transcript_zh` 已有，所以直接走 anchored，文字准确

### 相关文件

`audio/`（`__init__.py` / `tts_track.py` / `segment.py` / `anchored.py` / `asr_cloud.py` / `asr_local.py`）、`database/audio.py`、`routes/audio.py`、`knowledge/audio_upload.py`、`knowledge/audio_fetch.py`、`scripts/audio_worker.py`、`static/app.js` 的 `_ra*` 一组。测试见 `tests/test_audio_track.py`、`tests/test_audio_worker.py`、`tests/test_audio_upload.py`、`tests/test_youtube_audiobook.py`。

---

## API 接口

```
# 牌组 & 预设
GET    /api/decks                                    → 带到期数量的牌组树（?lang= 过滤）
POST   /api/decks ；PUT/DELETE /api/decks/{id}       → 创建 / 重命名 / 软删除（进垃圾桶）
GET/PUT /api/decks/{id}/preset                       → 预设（yùshè - preset）设置
GET/POST /api/presets ；DELETE /api/presets/{id}
GET    /api/langs                                    → 当前使用的语言列表
GET    /api/mode                                     → {offline, local, hard_offline}（#612/#625；offline 是实时值，本地模式下每 60 秒轮询）
GET    /api/tasks                                    → 当前正在跑的后台任务（#821）：{tasks[{id,kind,icon,label,detail,percent,started_at}], count}

# 一键同步（#625，只在 LOCAL_MODE/OFFLINE_MODE 下注册；服务器上返回 404）
POST   /api/sync/start[?mode=sync|pull]              → 后台跑 sync_offline.sh，立即返回；重复提交 409
GET    /api/sync/progress                            → {running, lines[], ok, error, started_at, finished_at}

# 垃圾桶
GET  /api/trash ；POST /api/trash/{deck_id}/restore
DELETE /api/trash/{deck_id} ；DELETE /api/trash      → 永久删除 / 清空

# 复习（均支持可选 ?lang= 过滤/隔离队列）
GET  /api/today/{deck_id}/{category}                 → {card, counts}
GET  /api/today-mixed/{deck_id}                      → 混合复习模式
GET  /api/today-unfinished ；/api/today-unfinished-decks
POST /api/review                                     → {card_id, rating, user_response?} → {next_card, counts}
POST /api/review/undo ；POST /api/review/requeue
POST /api/cards/{card_id}/bury | unbury | leech
POST /api/review/due-notify-check[?force=true]       → 复习收尾提醒检查（#701）；条件不满足时不发信也不算失败，返回判定明细

# 暂停
POST /api/decks/{id}/creating/toggle-suspension
POST /api/decks/{id}/categories/{cat}/toggle-suspension
POST /api/decks/{id}/toggle-all-suspension

# 故事 & 语音（均支持可选 ?lang=）
GET  /api/story/{deck_id}/{category}                 → 今日活跃故事（如无则生成）
POST /api/story/{deck_id}/{category}/regenerate ；GET .../history ；GET .../count
POST /api/story/{deck_id}/{category}/cancel          → 中止正在跑的生成（#828）；没有在跑返回 {cancelled:false}（不假装取消过）
GET  /api/tts-file ；POST /api/preload-session/{deck_id}/{category}
GET  /api/tts-progress/{deck_id}/{category} ；GET /api/story-progress/{deck_id}/{category}
POST /api/story-sentence/{id}/star                   → 给句子加星/取消，body {starred: bool}（#692）；句子不存在 404
GET  /api/stories[?lang=&limit=]                     → 所有生成过的故事，倒序（#1023）；不含句子；排除 category='again'
GET  /api/stories/{id}                               → 单篇故事 + 全部句子；不存在 404
GET  /api/sessions[?lang=&limit=]                    → 学习会话（#1023）：从 review_log 按 30 分钟停顿切分，不建表
GET  /api/starred-sentences[?lang=&limit=]           → 全部加星句子，附生成模式/模型/episode_id/牌组/来源 + story_id/has_prompt（#692、#697）
GET  /api/story-prompt/{story_id}                    → 生成该故事的完整提示词（#697）；故事不存在 404
                                                       **不能**写成 /api/story/{id}/prompt——GET /api/story/{deck_id}/{category} 注册在前会把它当 category='prompt' 吃掉

# 知识库（播客爬虫 #479 泛化，#650–#655；详见「知识库」节）
POST /api/knowledge/add                               → body {url, china_critical?}（#731，默认 false）→ 新素材 {episode_id}；已存在 {status:"already_exists", episode_id}；不转录不摘要，前端拿 id 后另调 .../process
POST /api/knowledge/add-text                          → body {text, title?, author?, source_url?, china_critical?}（#668；#833 起除 text 外全可选，留空由 AI 从正文抽取）→ 同上契约
POST /api/knowledge/add-file                          → multipart：file（.txt/.md/.pdf/.docx，≤10 MB）+ title?/author?/source_url?/china_critical?（#835）→ 同上契约；未知类型 / 抽不出文字 / 正文太短均 400
GET    /api/knowledge/{episode_id}/chat               → 该素材的对话（#945）：{model, messages[{id,role,content,model,created_at}]}；没聊过是空数组不是 404；素材不存在 404
POST   /api/knowledge/{episode_id}/chat               → body {message, model?} → 追加一轮，返回刚存的两条消息；AI 失败 500 且**库里什么都不写**（半截对话比报错更糟）；没转录也没摘要 400；AI 关闭 400
DELETE /api/knowledge/{episode_id}/chat               → 清空该素材的对话；没有对话返回 404（不假装成功）
GET  /api/translate-selftest[?lang=zh&text=]          → 翻译通道自检（#1142）：逐条通道各问一次，返回 {working:[通道名], results:[{transport,ok,ms,result|error,cooldown_seconds?}]}
                                                       翻译全线静音时开这个页面——拦截页标题就在 error 里；lang 非法 → 400
POST /api/new-words                                   → body {text, lang?='zh', mode?='new'|'all'} → {words:[{word,pinyin,definition_de,hsk}]}（#1006）
                                                       只调 `annotate.annotate_summary()`（mode='new'，只调用方：复习听力提示滑块的中间档、与阅读模式同一个判定）不写第二套生词判定；空文本返回空表不算错误
                                                       mode='all'（#1018）→ `annotate.all_words()`：不按"是否生词"过滤，返回文本里**全部**切分出来的词（含已认识的），零 AI，翻译走 `translator.translate_batch()`
                                                       调用方：`static/app.js` 的 `_makeWordsTappable()`——Cmd/左滑显示全部释义（#996）第二遍渲染，用它给生词表以外的词也套上（不可点击的）释义 span；生词仍走第一遍，保留 ★List/✓Known 点词面板
GET/POST /api/known-words ；DELETE /api/known-words/{word} → 已认识词库（#710）：标记后 zh_annotate 不再当生词；不建卡不排程；DELETE 词不在表里返回 404（不假装成功）
POST /api/podcast/check                              → 跑一轮抓取，返回汇总 {new, summarized, emailed, failed}
GET  /api/podcast/episodes                            → 统一素材列表（不含转录全文；手动处理中的单集 status 显示为 processing）
                                                       #936 起：?sort=processed_at|published_at|created_at|title|author|duration & ?order=asc|desc（白名单，未知值回落默认而不是 400）
                                                       筛选轴 ?kind= ?platform= ?author= ?tag= ?status= 均**可重复**（轴内 OR、轴间 AND）；?since=YYYY-MM-DD、?feed_id=、?list_id=
                                                       ?include_archived=（默认 false，归档素材默认不出现）
GET/POST /api/knowledge/lists ；PUT/DELETE /api/knowledge/lists/{id}      → 列表管理（#940）；内置 Read Later 可改名不可删（删返回 400）；重名 409；不存在 404
POST /api/knowledge/lists/{id}/items ；DELETE .../items/{episode_id}      → 加入/移出列表；加入幂等；移出不在其中的返回 404（不假装成功）
POST /api/podcast/episodes/{id}/archive[?archived=false]                  → 归档/取消归档（#940）；归档素材默认列表视图不显示
GET  /api/knowledge/search?q=&limit=                   → 全文搜索（#939）：转录 + 两份摘要 + 各语言 rendition + 标题/作者
                                                       一条素材一行结果，带 fields[] 与 snippet（命中用 \x02/\x03 哨兵包住）；q 为空 → 400
POST /api/knowledge/reindex                           → 全量重建索引（正常不需要，写路径自己维护；索引与源漂移时的唯一修法）
GET  /api/knowledge/facets                            → 筛选栏所有下拉的选项，一次拿全（#936）：{kinds,platforms,authors,statuses,feeds,tags,lists,archived_count}
POST /api/podcast/episodes/{id}/retag                 → 重跑 AI 标签（#938，同步）；只替换 source='ai' 的行，手打标签不动；无摘要 → 400；不存在 → 404
GET/PUT/DELETE /api/knowledge/tags[/{id}]             → 标签管理（#938）：PUT 改名，**改成已存在的名字即合并**；名字为空 → 400；不存在 → 404
GET  /api/podcast/episodes/{id}                       → 详情（摘要 + 转录 + HSK 生词）
PATCH /api/podcast/episodes/{id}                      → 手改元数据（#937）：body 可含 title/title_en/author/platform/published_at/youtube_url/tags
                                                       只带改动的字段；空串=清空，缺席=不动；未知字段忽略；published_at 非 YYYY-MM-DD → 400；不存在 → 404
                                                       写进去的列记入 manual_fields，此后所有 AI 路径不得覆盖；tags 存 source='user'
POST /api/podcast/episodes/{id}/retry                 → 同步重跑单集（error/no_transcript/pending；#491/#500）
POST /api/podcast/episodes/{id}/process               → 手动触发单集转录+摘要（后台线程，立即返回；重复提交 409；#502）
POST /api/podcast/episodes/{id}/notify                → 按需重发通知，body {channel: signal|email}（同步；仅 summarized；重发不更新 email_sent_at；返回 {sent}，失败时 sent:false 带 detail；#530）
GET  /api/podcast/episodes/{id}/fulltext[?lang=zh]    → 已缓存的全文阅读版 {status:"ready", text, new_words}；没有则 {status:"absent"}（#972）
                                                       **永不生成** —— 打开详情页不该悄悄跑一次几万字的翻译
POST /api/podcast/episodes/{id}/fulltext[?lang=zh]    → 生成全文阅读版（同步，谷歌翻译无 AI 花费）；失败 502 带原因且**不写库**
POST /api/podcast/episodes/{id}/regenerate-summary    → 仅重跑摘要步骤（后台线程，复用已存转录，不重发通知；仅 summarized 且有转录；失败不动旧摘要/状态；#567）
GET/POST /api/podcast/feeds ；PUT/DELETE /api/podcast/feeds/{id} → RSS 源管理（#502；POST 抓取验证并提取节目标题；PUT 改 auto_process/title）
GET/PUT /api/podcast/config                           → 读/改设置（email_to/detail_level/enabled/transcriber/whisper_max_minutes/summarizer[auto|api]（#510）；feeds 已迁到 podcast_feeds 表（#502），whisper_fallback、channel_url、channel_id、whisper_title_filter 已废弃但兼容，#497）

# 提示词版本库（#581 单份自定义 → #610 每模式多个命名版本；story/qa/expository/podcast，仅中文）
# prompt_presets 表：每 mode 可存多个命名版本，最多一行 is_active=1；无生效版本 = ai.DEFAULT_PROMPT_TEMPLATES 内置默认
GET    /api/prompt-template/{mode}                   → {template, default, is_custom, variables, presets[], active_id}
DELETE /api/prompt-template/{mode}                   → 取消生效（回内置默认；#610 起不再删除已保存版本）
POST   /api/prompt-presets/{mode}                    → 新建命名版本并设为生效（body {name, template}，须含 {words}；重名 409）
PUT    /api/prompt-presets/{id}                      → 改名/改内容（body {name?, template?}）
POST   /api/prompt-presets/{id}/activate             → 设为该 mode 唯一生效版本
DELETE /api/prompt-presets/{id}                      → 删除该版本
# 旧的 PUT /api/prompt-template/{mode} 已由 POST/PUT /api/prompt-presets/* 取代（#610）

# 成本
GET  /api/costs                                      → 成本历史（动作分组；balances 列出各提供商余额，#580；Again 单句重生成有正式标签且相邻同标签 30 分钟内合并，#578）
GET  /api/costs/call/{id}                            → {prompt, response}（完整提示词含 [system] 段 + AI 回答，各截断 3 万字符，#579）

# 其他
POST /api/import                                     → 触发 YAML 导入
GET  /add[?word=生态&day=today|tomorrow|list&lang=zh|fr] → 独立加词页（#668，可收藏/存主屏；不加载 app.js）；带 word 参数时打开即自动提交（#686，供 iOS 快捷指令用），提交后从地址栏抹掉该参数以免刷新重复扣费；lang（#726）每种语言一个快捷指令
GET  /save                                           → 独立素材收藏页（#681，🔗 Link / 📋 Text / 📎 File 三个标签，#835；同样不加载 app.js）

# 书籍阅读器（#836，详见「书籍阅读器」节）
GET    /api/books                                    → 书列表（每本带 progress = {语言: 页码}）
POST   /api/books                                    → 上传 EPUB/PDF（multipart：file + 可选 title/source_lang/char_budget）
                                                       → {job_id}；解析+切页在后台线程，抽不出正文时任务失败且不入库
GET    /api/books/upload-progress/{job_id}           → 轮询上传解析结果；未知 job → 404
DELETE /api/books/{id}                               → 删书（级联删页/rendition/进度 + 磁盘原件）；不存在 → 404
GET    /api/books/{id}/page/{page_no}[?lang=zh]      → 该页译文+生词 {text, new_words, ref_label, page_count, cached}
                                                       未缓存时同步翻译+标注（几秒）；翻译失败 → 502 且**不写库**；越界 → 404
POST   /api/books/{id}/progress                      → body {lang, page_no}；进度按 (书, 语言) 各存一份

# 信箱（#960，详见「信箱」节）
GET    /api/mailbox[?offset=&limit=&q=&range=week|month|all] → 收件箱一页（倒序），只取信封；不下载正文、不改任何标志位
                                                       range 默认 week（日历周，周一起，#968）；非法值回落默认而不是 400
                                                       屏蔽发件人的邮件不返回，返回 hidden 计数说明少了几封
DELETE /api/mailbox/{uid}[?uidvalidity=]             → 移到 [Gmail]/Trash（#968），30 天内可恢复；不做 expunge
POST   /api/mailbox/{uid}/process[?uidvalidity=]     → 取这封（BODY.PEEK）→ 入库 → 摘要交给播客那条 process
                                                       正文无法成文 → 400 带原因（不建空条目）；UID 过期 → 502 让前端刷新
                                                       已存在 → {status:"already_exists", episode_id}，不二次付费
GET    /api/mailbox/senders[?refresh=1&range=]       → 按发件人聚合（封数按 range 统计，缓存按 range 分开）（扫描结果 ∪ 已订阅），已订阅优先、再按封数倒序（#965）
                                                       缓存 5 分钟，refresh=1 绕过；IMAP 不可达时仍返回已订阅的发件人（退订不能依赖邮箱在线）
PUT    /api/mailbox/senders                          → 订阅/退订，body {address, auto, name?}（订阅会自动解除屏蔽）
PUT    /api/mailbox/senders/block                    → 屏蔽/解除，body {address, blocked, name?}（屏蔽会清掉自动开关，#968）
DELETE /api/mailbox/senders/{address}                → 忘掉该发件人的设置（回到手动、不屏蔽）；**不删任何邮件**；无该行 → 404

# AI 词典（#746，详见「AI 词典页」节）
GET    /dict[?q=anordnen]                            → 独立词典页（不加载 app.js）；带 q 时打开即查询并抹掉参数
POST   /api/dict/lookup                              → body {query, lang?='zh', model?, replace_id?} → {id, created_at, query, result}
                                                       同步约 5–15 秒；query 空 / lang 非 zh / AI 关闭 → 400；解析失败 → 500 且**不写库**
                                                       replace_id（#777，Repeat 按钮）→ 覆盖该行而非新增；行不存在 → 404；失败时旧答案不动
POST   /api/dict/lookup-stream                       → 同上 body，流式（#1381）：text/event-stream，事件 {type:"delta",text} … 最后 {type:"done",record}（record 同 /lookup 返回）或 {type:"error",detail}
                                                       开流前的校验失败（空 query / 非法 lang / AI 关闭 / replace_id 不存在）仍是普通 HTTP 400/404；流内失败只发 error 事件且**不写库**
GET    /api/dict/history[?q=&limit=]                 → 历史列表（不含 result_json；q 对 query/headline 做 LIKE）
GET    /api/dict/history/{id} ；DELETE /api/dict/history/{id}  → 单条 / 删除；不存在均 404（不假装成功）
POST   /api/dict/chat                                → 无状态词典聊天（#1510）：body {messages:[{role,content}], lang, model?}（只保留最后 20 条，最后一条必须是非空 user，否则 400）
                                                       → {reply, entry|null, add[], model, id|null, history_text}；entry 非空时按 /lookup 同样入 dict_queries；解析失败 500 且不写库
GET    /api/quick-chats[?limit=] ；GET /api/quick-chats/{id}  → 快捷窗口聊天历史（#1584）：列表（无 turns，带 turn_count）/ 单个完整对话；不存在 404
PUT    /api/quick-chats                              → body {id?, lang, title?, turns[]}：整段对话 upsert，返回 {id, updated_at}；turns 空 / lang 非 zh|fr|es → 400；id 不存在 → 404；title 留空取首轮 user 前 80 字；只留最后 200 轮
DELETE /api/quick-chats/{id}                         → {ok:true}；不存在 404
GET    /quick                                        → Mac 快捷窗口页（#1510，不加载 app.js）
POST /api/words/{id}/to-day                          → 词条详情页 → Today / → Tomorrow：body {day, confirm?}；只在 ★ List → 直接提升；已在学 → 先返回 needs_confirmation，confirm=true 才重置为新卡（同 #675/#888）
POST /api/add-word-ai                                → 界面内添加生词（#627）；body {word_zh, day?:today|tomorrow|list, lang?:zh|fr}（#636、#677；#715 起界面一律传 list，接口三值仍有效；lang 见 #726，已存在的词按 entries.lang 落点、不听该参数）；新词返回 {job_id}，已有词直接返回 {status}。**全应用唯一的加词入口**（#643）：顶栏 ＋、播客生词表格、复习界面长按菜单都走它
GET  /api/add-word-ai/progress/{job_id}              → 轮询后台生成+导入的结果
POST /api/{es|fr}/irregular-form-cards                 → 给收藏里的西语不规则动词补缺的形态卡（#1296；#1539 起只建不规则时态）：{created[], skipped[], errors[], activated[]}；零 AI、幂等；无 es 词汇表 → 400
                                                       可选 body {"activate": true}（#1438）→ 同时把 Saved 里的形态卡搬进今天的 creating 牌组并同步暂停；activate 非布尔 → 400；无 body 照旧
GET    /api/es/tense-focus                           → 今日时态（#1434）：{settings, current, available}
PUT    /api/es/tense-focus                           → 部分更新 {enabled?, tenses?, days?}；校验失败 400；成功后同步形态卡暂停（#1438）
POST   /api/es/tense-focus/step                      → body {delta: 1|-1}，前进/后退一个时态；同样同步形态卡暂停
GET    /api/{es|fr}/verb-slot-weights                  → 西语动词槽位权重（#1306）：{weights, defaults, labels{tenses,persons}}
PUT    /api/{es|fr}/verb-slot-weights                  → body {tenses:{code:w}, persons:{code:w}}；未知代码/负数/非数字/整组全 0 → 400；返回同 GET
DELETE /api/{es|fr}/verb-slot-weights                  → 恢复默认权重；返回同 GET
GET  /api/browse                                     → {deck_id?, category?, state?, q?, lang?}
GET  /api/browse-words[?lang=] ；GET /api/search-words?q=[&lang=]  → Browse 页的词表/搜索（#815）：按 **entries.lang** 过滤（不是 decks.lang——无卡片的 reference 词条也要出现），不传则返回全部；前端还按语言过滤侧栏牌组树、非中文时隐藏 Hanzi 区
DELETE /api/word/{id}                                → Browse 单行 🗑：硬删除词条及其全部卡片（级联，不进垃圾桶）；不存在返回 404（不假装成功）
GET  /api/stats ；/api/retention ；/api/card-evolution（均支持 ?lang=）
```

---

## 桌面侧边菜单按钮（#1496）

顶栏左侧 ☰ 在所有屏幕宽度下可见，点击复用 `toggleSideMenuCollapsed()`：桌面 ≥1000px 折叠/展开常驻菜单并保存 `sideMenuCollapsed`，与 ⌘B 一致；窄屏保持抽屉开关行为。即使桌面菜单已收起，也可通过按钮进入 Settings。

## 复习语速按语言保存（#1700）

复习卡上的语速滑块（☆/★）默认值按语言分开：`localStorage` 键 `reviewTtsRate:<lang>`，语言取当前卡片（`currentCardLang()`），每张卡在 `showFront()` 时按该卡语言重置。无后缀的旧键 `reviewTtsRate` 只作回退读取，不再写入（同 #1426）。知识库/听读播放器的语速（`knowledgeTtsRate`）不受影响。测试 `tests/review_rate_lang.test.cjs`。

## 复习语速控件（#1702 → #1704）

卡片头只有一个药丸按钮 `#review-rate-btn`（显示 `1.35×`，与已存默认值不同时变蓝）。点开是速度选择器 `#review-rate-picker`（`story-setup.js` 的 `_rrp*`，照搬 lernapp 播放器的 `speedPicker()`）：大号数值、横向刻度尺（0.5–2，0.05 吸附，手指滑/鼠标拖/方向键）、圆形快捷键 0.75/0.9/1/1.25/1.5、`☆ Save as default (LANG)` 存当前卡片语言的默认值（#1700）。改动立即生效，点外面或 Esc 关闭，卡片隐藏语速时自动关闭。快捷键 `nudgeReviewTtsRate()` 不变。

## 重组句子翻译常驻（#1494）

Creating 正面工具栏在「译文」旁提供 👀 按钮，复用 `alwaysTranslation` localStorage 偏好。开启后立即显示翻译，并保留到下一张卡及刷新；关闭只改变后续默认，不隐藏当前翻译。手动隐藏翻译仍会取消常驻偏好。没有翻译时不显示按钮。

## 测试（`tests/`，`pytest tests/` 全套约 11 秒）

- **隔离数据库只能打 `database.core.DB_PATH` 这个补丁**：`database/__init__.py` 是 `from .core import *`，`database.DB_PATH` 只是一份名字副本，`get_db()` 读的是 core 的模块全局。打错位置不会报错，测试会**静默写进真实的 `data/srs.db`**（#615，`test_importer`/`test_api` 曾这样跑了很久）。`tests/conftest.py` 还额外把 `DB_PATH` 指向临时目录兜底
- `conftest.py` 有个 autouse 夹具把 `tts._ensure_cached` 打桩——否则故事相关的测试会真的去连 edge-tts（曾让 `test_api` 从 2 秒变成 85 秒，且断网必挂）
- **AI 要打桩在 `ai._call_api` 上**，不要打在某个提供商的客户端上：默认模型换过（Claude → DeepSeek），打在 `anthropic.Anthropic` 上的补丁会静默失效（#615）
- 导入器建的牌组嵌套在 `All` 下面。用 `get_or_create_deck("Kouyu")` 查找会因为默认 `parent_id=None` **新建一个空牌组**，查什么都是空——按名字查已存在的牌组（见 `test_importer.deck_id_by_name`）
- 测试替身的签名/返回格式会随生产代码漂移而悄悄作废。桩函数尽量吃 `**kwargs`，断言写在稳定的契约上

---

## 规范与约束

- 所有数据库访问通过 `database/` 包——其他文件不写原始 SQL（`import database` 仍然有效）
- 保持 `ai.py` 简洁——每种提示词类型对应一个函数；AI 返回的格式错误 JSON 始终用 try/except + 回退处理
- 允许的外部依赖：`fastapi`、`uvicorn`、`anthropic`、`openai`、`edge-tts`、`pyyaml`、`python-multipart`、`jieba`、`pypinyin`、`alibabacloud_tingwu20230930`、`zhconv`（NotebookLM 转录繁转简，#500）（播客通义听悟转录主力，#498，官方 SDK）、`notebooklm-py`（播客 NotebookLM 可选转录，#486，非官方库，凭据文件一次性从本地拷到服务器，见 `scripts/README.md`）、`youtube-transcript-api`（知识库 YouTube 字幕摄取，#651）、`trafilatura`（知识库文章正文抽取，#652）、`pypdf` + `python-docx`（知识库文件上传，#835；`pypdf` 同时供书籍阅读器读 PDF，#836）。**EPUB 走标准库解析，不加 `ebooklib`/`beautifulsoup4`**（#836）。新增依赖必须同步更新 `requirements.txt`。播客转录链的 Whisper/NotebookLM 两条路径（听悟提交直链不需要）需要系统级 `ffmpeg`（`apt install ffmpeg`，不是 Python 依赖，缺失时该功能自动跳过）
- 前端无构建步骤——直接编辑 `static/` 下的文件
- API 密钥只从环境变量读取，绝不写入代码或仓库
- **不要在 8000 端口跑测试服务器**——Daniel 的浏览器连着它
- API 价格表在 `database/stats.py` 的 `_MODEL_PRICING`（含 `_PRICING_AS_OF` 生效日期）；各提供商都没有价格查询 API，价格变动或新模型上线时需手动更新该表，并同步 `static/index.html` 里的静态价格表（设置弹窗 `price-table-popup`）
