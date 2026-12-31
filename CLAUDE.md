# 中文间隔重复系统 — 项目说明

> 🔴 **全局规则（`~/.codex/AGENTS.md`）照常适用，这里不重复。本文件只放项目专属规则。**

> **所有 AI 代理（dàilǐ - agent）和开发者必须遵守（zūnshǒu - comply with）以下规则。这些是固定规则，不是建议。**

## 🔴 进行中：多用户发布（#1748）

接手这项工作时，先读 `docs/multi-user-release/HANDOVER.md` 和 `docs/multi-user-release/RESUME-PROMPT.md`。分支：`release/multi-user`；最新的工作在 `claude/gallant-ptolemy-envmog`（`release/multi-user` 的严格后代）。没有 Daniel 的明确授权，不得合并到 `main`、不得部署、不得迁移生产数据（覆盖 CLAUDE.md 的 R1/R3）。

## 详细文档索引（#1739）

本文件只放**每次会话都要知道**的东西。各功能的设计、坑和历史决定在 `docs/architecture/`（原文从本文件搬过去，一个字没删）。
🔴 **动哪个功能，先读对应的文件**——里面写的大多是踩过的坑，跳过它们就会重踩。新的架构决定写进对应文件，不要再堆回这里。

| 文件 | 内容 | 什么时候必须先读 |
|------|------|------------------|
| `docs/architecture/structure.md` | 项目目录与每个模块的职责 | 找不到某个功能在哪、新加模块 |
| `docs/architecture/config.md` | 启动脚本（`run.dev.sh` 等）、CLI、**全部环境变量** | 本地启动、加/改环境变量 |
| `docs/architecture/offline.md` | 笔记本本地/离线模式、同步脚本 | 动 `offline.py`、`sync_offline.sh`、同步路由 |
| `docs/architecture/scheduling.md` | FSRS-5、学习步骤、leech、队列（含 queue mix、新卡顺序）、同词多卡优先级、每日补充 | 动 `srs.py`/`fsrs.py`/`queue_manager.py`/预设/每日补充。🔴 改调度参数前先查牌组绑的是哪个预设（生产是 preset 2） |
| `docs/architecture/languages-verbs.md` | 多语言模型、`entry_forms`、西语/法语词汇表、动词槽位轮换、形态卡、变位模式卡、今日时态、带空位结构 | 动任何非中文逻辑、`verb_slots.py`、`verb_grammar/`、`lexicon.py`、`conj_patterns.py` |
| `docs/architecture/adding-words.md` | YAML 导入、界面内加词（唯一入口 `/api/add-word-ai`）、★ List、已有词重置 | 动加词/导入/`/add` |
| `docs/architecture/stories.md` | 故事模式（story/qa/paste…）、取消生成、🌐 跨语言复习、All 选择、Archive、加星句子 | 动 `ai.py` 的故事生成、`routes/story.py` |
| `docs/architecture/knowledge.md` | 知识库（摄取、摘要、rendition、标签、搜索、列表、Signal/邮件入口）、首页播客入口、生词标注、全文视图、信箱、书籍阅读器 | 动 `annotate/`、`zh_annotate.py`（其余知识库/播客/书籍/信箱代码已于 #1748 删除，本文件仅作历史参考） |
| `docs/architecture/review-ui.md` | 听力提示阶段、主题、任务指示器、复习收尾提醒、侧边菜单、语速控件 | 动复习界面这些部件 |
| `docs/architecture/browser-cache.md` | Service Worker（静态文件、TTS 音频）、IndexedDB 词表、localStorage 缓存、什么故意不缓存 | 动 Service Worker、本地缓存 |
| `docs/architecture/dictionary.md` | AI 词典 `/dict`（流式、Repeat）、Mac 快捷窗口 `/quick` | 动词典/快捷窗口 |
| `docs/architecture/api.md` | 全部 API 接口清单 | 加/改接口（改完同步更新它） |
| `docs/architecture/mcp.md` | MCP 服务器 `/mcp` 与 OAuth：在 Claude / ChatGPT 聊天里学卡片（#1864） | 动 `routes/mcp.py`、`oauth.py`、`routes/oauth.py` |
| `docs/architecture/android.md` | Android 外壳应用（WebView）：结构、行为与原因、提醒轮询、构建与签名（#1917） | 动 `android/`、`/api/review/due-status` |
| `docs/architecture/language-errors.md` | 语言错误收集与每日分析（只限 owner，只写令牌，#1935） | 动 `language_errors.py`、`routes/language_errors.py`、ingest 令牌 |

其他已有设计文档：`docs/multilang.md`、`docs/yaml-format.md`。

**最常用的命令**：开发 `bash run.dev.sh`（`data/dev.db`，AI 关闭）；测试 `pytest tests/`（约 11 秒）。

---

## 固定规则（MANDATORY RULES）

| # | 规则 | 说明 |
|---|------|------|
| R1 | **`main` 受保护；所有改动走 PR，做完直接合并，不要问** | 本机和云端会话都一样：Issue → 分支 → PR → CI 通过 → 自己合并到 `main`（Daniel 2026-11-25 明确要求）。合并后服务器约 1 分钟自动部署。做完就合并，不要再问「要不要开 PR / 要不要合并」；CI 失败绝不合并 |
| R2 | **每个功能都需要一个 Issue** | 先创建 Issue，再写代码；Issue/PR/提交信息全部用中文 |
| R3 | **CI 通过后 Claude 自行合并 PR** | （2026-07-05 起，由 Daniel 授权）Claude 完成整个流程：Issue → 分支 → PR → CI 通过 → `gh pr merge`。CI 失败绝不合并；Daniel 随时可事后审查或回滚 |
| R4 | **不改写、不纠正 Daniel 的聊天消息** | （2026-12-10 起，由 Daniel 决定）西班牙语练习规则已从全局移除；以后若恢复，以全局 `~/.codex/AGENTS.md` 为准；Issue/PR/提交信息仍用中文（R2） |
| R5 | **Claude 自己执行 Git/gh 步骤** | 直接运行 `gh issue create`、`git checkout -b`、`gh pr create` 等，无需等待 Daniel |
| R6 | **CLAUDE.md + `docs/architecture/` 是唯一事实来源** | 架构决策记在这里或对应的 `docs/architecture/<主题>.md`（见上面的索引）；新的功能细节写进主题文件，不堆回本文件 |
| R7 | **任何新代理都能接手** | 每个 Issue/PR 必须自给自足，不依赖聊天记录 |
| R8 | **开始任务前必须先查看 Issue** | 运行 `gh issue view <编号>` 读取完整背景 |
| R9 | **所有代码修改必须在分支上进行** | 先 `git checkout -b <分支名>`，再改文件 |
| R10 | **永远不要使用日语** | 回答和文件里都不用，话题涉及汉字时也一样 |
| R12 | **调查问题时定期汇报进展** | 每读几个文件就向 Daniel 汇报发现了什么、还缺什么 |
| R13 | **给 Daniel 的脚本必须带分步日志** | 全局规则「直接给脚本」之外，本仓库还要求：① 分步编号的 `echo` 进度提示（`== 步骤 2/4：… ==`）；② 每步说明在做什么，慢的步骤注明预计耗时；③ 结尾提示「把以上全部输出发给 Claude」——日志是事后诊断的唯一依据；④ 用完删除脚本（Daniel 2026-07-12 确认，保持） |
| R14 | **主会话编排，Sonnet 执行** | （2026-08-14 起，由 Daniel 决定；2026-09-05 起编排者可以是 **Opus 或 Fable**）主会话是编排者：读代码、定方案、写施工图、审查结果、跑 Git/gh 流程；**实现代码派给 Sonnet 子代理**，类型固定用 `implementer`（#1021，工具表里没有 Bash，物理上碰不了 Git）。见"代理编排"章节 |
| R15 | **回答又短又简单** | 先说结果，不复述过程（2026-08-14 起） |
| R16 | **技能里的「先得到批准再实现」门槛在本仓库无效** | 方案定了就直接动手（见全局「不确定才问，有推荐就直接做」） |
| R17 | **每个改动都要到所有版本** | （2026-12-26 起，由 Daniel 决定）新功能、改动和修复在同一个任务里做到 Web 和 Android（`android/`），涉及菜单栏功能（快捷窗口、划词高亮和翻译）时也做到 Mac（`mac/`）。逻辑放在网页或服务端；Android 直接显示网页，原生部分（提醒、菜单栏、快捷键等）要跟着改。2026-12-28 起 Mac 主窗口不再开发。某个版本不适合或做不到时，在最后的回答里说明 |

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

网页界面语言（#2029）按账户保存在 app_settings.ui_language，未设置时为德语。设置 → Darstellung → App-Sprache 可切换英语。GET/PUT /api/ui-language 独立于学习和翻译语言。static/js/ui.js 提供 uiText 和静态页面翻译，动态控件只翻译固定文案，不能翻译用户内容。牌组结束和等待时间由 static/app.js 的 _DONE_TEXT 按界面语言呈现。

英语（`en`）是独立的学习语言，牌组根目录为 English。沿用 CEFR 级别和拉丁字母注释器，例句导入字段为 `en` 和 `german`。词典将英语作为目标语言，德语作为释义语言。默认英式发音，可切换美式；无专用词频库、变位表或语法性别。

供个人使用的间隔重复（jiàngé chóngfù - Spaced Repetition）系统，为一位用户（Daniel，中文 HSK 4–5，法语 B1）打造。它用 AI 驱动的复习体验取代 Anki：每天根据到期词汇生成上下文故事。

**技术栈：**
- **后端：** Python + FastAPI；**数据库：** SQLite（标准库 `sqlite3`，无 ORM）
- **前端：** `static/index.html` + `app.js` + `style.css`，FastAPI 直接提供，**无构建步骤**（无 npm）
- **AI：** 多提供商（`ai.py`）——默认 `gpt-6-luna`；也支持 DeepSeek、ZhipuAI GLM、Qwen、Claude
- **语音合成（TTS）：** `edge-tts`（中文 `zh-CN-XiaoxiaoNeural`）；最低版本 `7.3.1`，适配微软新版连接算法并修复旧版 HTTP 403（#1269）。部署时必须安装满足 `requirements.txt` 的版本。
- **语言：** 界面标签英文，内容中文/法文

---

## 生产环境（2026-07-07 上线）

系统运行在一台 Linux VPS 上，Daniel 通过手机/电脑浏览器访问 `https://biangbiangmian3000.danielschreiber.eu`（登录保护；凭据不入库——仓库是公开的）。

**服务器用户（2026-12-13 起，#1730）：** 服务以独立用户 **`biang`** 运行（不能 SSH 登录、没有 sudo，只能 `sudo systemctl restart biangbiangmian3000`），代码在 `/home/biang/biangbiangmian3000`，部署日志 `/home/biang/deploy.log`，cron 全部由 `deploy/crontab.managed` 管理。代理只用 `ssh vps-agentes`（没有 sudo）：能读部署日志、`systemctl status`，读不到 `/home/biang` 里的文件。**生产库只读查询**：`ssh vps-agentes "sudo -n -u biang /usr/local/bin/db-readonly biang 'SELECT …'"`（实时数据，只允许 SELECT 和 `PRAGMA table_info` 之类，一次一条，最多 1000 行）。需要 root 或要动生产库的事，写成脚本让 Daniel 用 `sudo` 运行（规则见 `~/.codex/AGENTS.md`「服务器访问：没有 root」）。不再用 `ssh root@…` / `ssh anki@…`。

### 登录与认证

- **登录是 HTML 表单 + 长期签名 Cookie（#666）**，不是 HTTP Basic Auth：手机的密码管理器只保存**表单**登录，原生 Basic 弹窗它一律不存也不自动填，Daniel 每次进都要手打密码。`GET/POST /login`（`static/login.html`，两个输入框必须带 `autocomplete="username"` / `current-password`，这正是钥匙串识别的前提）→ 校验通过下发 `anki_session` Cookie（HMAC 签名，含过期时间戳，有效期一年，HttpOnly/SameSite=Lax，HTTPS 下 Secure）。签名密钥由 `AUTH_USERNAME`+`AUTH_PASSWORD` 派生 —— 改密码即自动作废全部旧会话，无需存密钥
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
- 允许的外部依赖：`fastapi`、`uvicorn`、`anthropic`、`openai`、`edge-tts`、`pyyaml`、`python-multipart`、`jieba`、`pypinyin`、`argon2-cffi`（账号密码哈希）。播客/知识库/转录相关依赖（`alibabacloud_tingwu20230930`、`zhconv`、`notebooklm-py`、`youtube-transcript-api`、`trafilatura`、`python-docx`）和书籍阅读器依赖（`pypdf`）已于 #1748 随功能移除。新增依赖必须同步更新 `requirements.txt`
- 前端无构建步骤——直接编辑 `static/` 下的文件
- API 密钥只从环境变量读取，绝不写入代码或仓库
- **不要在 8000 端口跑测试服务器**——Daniel 的浏览器连着它
- API 价格表在 `database/stats.py` 的 `_MODEL_PRICING`（含 `_PRICING_AS_OF` 生效日期）；各提供商都没有价格查询 API，价格变动或新模型上线时需手动更新该表，并同步 `static/index.html` 里的静态价格表（设置弹窗 `price-table-popup`）

### 学习语言
首次设置和语言开关共用账户选择，至少保留一种语言。旧账户按未停用的已有牌组识别，首次保存后由 language_selection_explicit 和 disabled_langs 决定。启用时补建缺失的语言根牌组，停用保留数据。首页和词典使用 /api/langs，空牌组也显示。

### 首页语言行（#2031）
展开时，同名根牌组的子牌组直接显示在语言行下。只改变显示层级，保留原始树用于统计和复习。

### 只背单词（#2012）
故事设置的 Words only 按钮只影响本次复习。各语言设置的 Always review words only 保存在当前浏览器的 `wordsOnly:<lang>`，开启后跳过故事和已有句子。All 共用一篇故事，只要包含开启此选项的语言，整轮就用快速模式。

### Story Setup（多用户）
成员可选故事或纯单词，故事支持主题、难度及中文语法，两个模式都能选语音。高级模式、模型和批量大小仅管理员可选。混合复习与重新生成均用 /count 的生成词表估算句数，已考虑兄弟卡埋藏及词条去重。

### 句中点词
例句、故事全文、归档和收藏/标记句子进入视口后使用 mode=all 查询，按句子语言显示释义并加入列表。法语和西语包括单字母词和专名，法语省音前缀按完整词形查询。生词筛选仍单独处理。

### Dictionary 列表导入
独立 /dict（#2030）底部输入，最新问答在下方，重复查询原位更新。时钟打开历史记录。查询和加词均使用与主应用相同的 /api/langs，只有多语言时显示切换按钮。

独立 /dict 顶部的 Add words（static/word-list.js）支持每行一个词或句子，最多 30 行、4000 字符。Settings → Languages 的 native_language 按账户保存（de 默认，另支持 en）。/api/word-list/preview 通过 ai.dictionary_drafts 补齐双语文本，仅返回草稿。/api/word-list/save 在同一事务内按用户确认的文本建词和卡片，跳过同语言已有词条，不重置进度。★ 全部暂停，今天和明天使用每日分类牌组。与单词生成不同，列表不额外生成完整词典资料。测试见 tests/test_word_list.py。
中文卡片背面可用 Pinyin 按钮或 P 键切换，也可在 Settings → Languages → Chinese 设置。设备保留最后选择；无法对齐时显示独立拼音行。
中文组句正面在翻译旁提供独立的 Pinyin 开关（bankPinyin），只标注给出的汉字与打乱的词块，保留目标空格。

### 点词翻译
shared.js 的 bindWordTranslation 用 Intl.Segmenter 和点击位置定位单词，保留选区和 Markdown。/translate 按当前翻译方向或反向查询，词典例句、说明、笔记和词源按词条语言译成德语。句子释义未加载或失败时也能点词，失败的请求不再永久缓存。
