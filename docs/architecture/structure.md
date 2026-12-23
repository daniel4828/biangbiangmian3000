# 项目结构

> 从 `CLAUDE.md` 原文搬来（#1739）。改这一块之前先读完本文件；改完的架构决策写回这里。

## 项目结构

```
├── CLAUDE.md              # 本文件
├── main.py                # CLI 入口 + FastAPI 应用（含 Basic Auth 中间件）
├── static_assets.py       # 静态文件内容哈希：给 HTML 里的 /static/ 链接加 ?v=<哈希>，哈希匹配的请求缓存一年（#1764）
│
│   # ── 多用户（#1748）──
├── auth.py                # 账号规则与流程：Argon2id 密码哈希、令牌、校验、登录限流、会话、邀请、找回（SQL 在 database/accounts.py）
├── web_auth.py            # 多用户请求认证（T31）：纯 ASGI 中间件，解析会话 Cookie `bbm_session`（脚本回退 Basic），未认证 401/303，CSRF 同源检查，在 account_context.use() 里运行下游
├── account_context.py     # 每请求的账号上下文（T10）：ContextVar，`get_db()` 据此选库并失败即关闭；线程要用 spawn()/submit()
├── account_state.py       # 按账号隔离的进程内注册表（T40）：ScopedDict / ScopedSet
├── route_policy.py        # 每条 HTTP 路由的访问类别（T41）：public / member / owner / admin，唯一事实来源，`tests/test_route_authorization.py` 校验
├── limits.py              # 每账号费用上限（T43）：每日 AI 预算与每日新合成 TTS 字符数，owner 与单用户不限
├── usage_limits.py        # owner 在界面里设的每账号限额（#1859）：Codex %、API 美元、TTS 字符；控制库设置，账号值 → 默认值 → 环境变量
├── usage_overview.py      # 管理员用量总览（#1859）：按账号/动作/模型汇总，只含数字和去掉内容的名称；路由在 routes/usage.py
├── ai_access.py           # owner 在界面里管理 AI 密钥（#1911）：测试密钥、原子改写 .env、认证失败的友好提示；路由在 routes/ai_settings.py
├── codex_login.py         # 在界面里重新登录服务器的 Codex（#1911）：`codex login --device-auth` 的单进程状态机 + 登录是否有效的检查
├── log_privacy.py         # 日志隐私规则（T71）：绝不记录学习内容、令牌、Cookie
├── owner_adoption.py      # 把现有单用户库原地收编为 owner 账号（T50）：预检 → 备份 → 指纹 → 账号 → 加法迁移 → 校验，可重复执行
├── mailer.py              # 纯 SMTP 发信（复习收尾提醒 #701 用，原在 podcast.py，#1748 搬出）
├── languages.py           # 语言注册表（每种语言的 TTS/翻译源/分词/AI 提示词参数/功能开关）
├── schema.sql             # 数据库模式
├── database/              # 所有数据库访问（其他文件不写原始 SQL）
│   ├── core.py            # 连接管理、迁移
│   ├── cards.py / decks.py / entries.py / presets.py / stories.py / browse.py / stats.py
│   │                      #   （podcast/knowledge/knowledge_chat/mailbox/audio/search/home 已于 #1748 删除，表留在库里）
│   ├── accounts.py        # 控制数据库 data/accounts.db 的全部 SQL（#1748）：账号、邀请、会话、找回链接、审计、登录尝试计数；不被 `database/__init__.py` 星号导入，用 `from database import accounts`
│   ├── onboarding.py      # 新成员首次使用状态与引导写入（T62）：三条 LIMIT 1 查询 + 一个事务里的 `apply_onboarding()`
│   └── review_ops.py      # 复习操作表（T21/T22）：重试保护（客户端 op_id）与持久化 Undo，作用在当前账号自己的库上
├── routes/                # FastAPI 路由模块
│   ├── browse.py / decks.py / imports.py / review.py / story.py / words.py（known-words / new-words / translate-selftest，#1748 前在 knowledge.py；translate-sentences 已于 #1758 移除）
│   ├── account.py         # 账号路由（T31，仅多用户模式，否则 404）：登录/登出、邀请、找回、自己的账号、管理员功能
│   ├── onboarding.py      # 新成员首次使用引导（T62）：`GET/POST /api/onboarding`
│   ├── tasks.py           # 顶栏后台任务指示器（#821）：`GET /api/tasks` 聚合各子系统已有的进度状态
│   ├── sync.py            # 一键同步（#625，只在笔记本实例注册）
│   ├── queue_manager.py   # Anki v3 风格持久会话队列
│   └── utils.py           # 共用工具（DISABLE_AI, leaf_ids, queue_manager 单例）
├── static/                # 前端（#1668 起 app.js 拆成多个普通 <script>：static/app.js = 核心/状态，static/js/{account,onboarding,home,browse,settings,tools,review,story-setup,misc,stats,archive,shell,boot}.js（另有 key-capture.js、word-tools.js；loader.js 紧跟 app.js——视图内联加载遮罩 `viewLoaderShow()` 与导航票据 `viewTicket()`，#1775），按 index.html 的顺序加载，boot.js 必须最后；加载时只能用本文件或更早文件里定义的名字。knowledge.js / player.js / knowledge-detail.js / save.html 已于 #1748 删除。测试读前端源码一律走 tests/frontend_source.py / .cjs，别再直接读 static/app.js；index.html + style.css；shared.js = 两页共用的 api()/addWordViaAi()，add.html = 独立加词页 #668，dict.html = 独立 AI 词典页 #746，login.html = 登录页 #666，invite.html / recover.html = 邀请与找回页（#1748）；这些独立页都故意不加载 app.js）
│   ├── js/account.js      # 每个账号的浏览器状态（T42）：设备级键保留，其余 localStorage/sessionStorage/Cache Storage 在换账号或登出时清空；`initAccountState()` 在 boot.js 之前执行
│   ├── js/onboarding.js   # 三步首次使用引导与空状态（T62）
│   ├── js/usage.js        # 设置里的「AI usage」页（#1859，仅管理员）：订阅额度、按人/操作/模型的用量、每人限额
│   └── js/ai_access.js    # 设置里的「AI access」页（#1911，仅 owner）：GPT 后端、Codex 登录、API 密钥
│
│   # ── 调度与导入 ──
├── srs.py                 # 调度编排：学习步骤、状态转换，调用 fsrs.py
├── fsrs.py                # FSRS-5 纯算法模块（DSR 记忆模型，无依赖）
├── importer.py            # YAML 词汇导入器（中文 + 法语格式）
├── yaml_fixer.py          # 修复 AI 生成的格式错误 YAML
│
│   # ── AI、内容与语音 ──
├── ai.py                  # AI 提供商调用（每种提示词类型一个函数）
├── （podcast.py / knowledge/ / audio/ / audio_worker.py / books/ 已于 #1748 删除；表和数据已由一次性脚本 `deploy/alte-daten-loeschen.sh` 在生产上删除（#1752，2026-12-21 运行后脚本已删）；历史设计见 `docs/architecture/knowledge.md`）
├── annotate/              # 生词标注分派（#804，原为知识库用）：__init__.py 按 languages 的 annotator 字段分派，zh 走 zh_annotate（原样不动），romance.py 是法语/西语实现（entry_forms 精确匹配，零词干还原）+ stopwords_fr/es.txt 功能词表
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
├── warmup.py              # 启动后后台预加载 jieba 和动词词汇表索引（#1771）：单用户模式按有牌组、未关闭的语言；多用户只预加载 jieba；绝不抛异常
├── tts.py                 # edge-tts 封装（离线模式下只读缓存，#612；缓存保留 7 天，#1752）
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
├── scripts/               # morning_pregen.py（早晨预生成故事+TTS）、due_check.py（复习收尾提醒定时脚本，#701）、offline_sync_server.py + offline_tts_manifest.py（离线同步，#612）、fsrs_optimize.py（用 review_log 训练个人 FSRS 权重，#629）、多用户运维脚本 adopt_owner.py（收编 owner，T50）/ backup_all.py（整套备份，T80）/ restore_set.py（整套还原，T80）/ accounts.py（账号管理：邀请、找回、启停，T31）+ README
├── docs/yaml-format.md    # YAML 词条格式完整文档
└── data/
    ├── srs.db             # SQLite 数据库（生产版在服务器上！）
    ├── accounts.db        # 多用户控制数据库（`ACCOUNTS_DB`，#1748）
    ├── users/             # 非 owner 账号的数据：`<账号 id>/srs.db` 与 `files/`（`USERS_ROOT`）
    ├── books/             # [遗留] 旧版上传的 EPUB/PDF 原件（功能已移除，文件保留）
    └── tts/               # TTS 音频缓存（7 天没用过就删，scripts/prune_tts_cache.py，#1752）
```

---
