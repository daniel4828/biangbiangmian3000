# 项目结构

> 从 `CLAUDE.md` 原文搬来（#1739）。改这一块之前先读完本文件；改完的架构决策写回这里。

## 项目结构

```
├── CLAUDE.md              # 本文件
├── main.py                # CLI 入口 + FastAPI 应用（含 Basic Auth 中间件）
├── languages.py           # 语言注册表（每种语言的 TTS/翻译源/分词/AI 提示词参数/功能开关）
├── schema.sql             # 数据库模式
├── database/              # 所有数据库访问（其他文件不写原始 SQL）
│   ├── core.py            # 连接管理、迁移
│   └── cards.py / decks.py / entries.py / presets.py / stories.py / browse.py / stats.py
│                          #   （podcast/knowledge/knowledge_chat/mailbox/audio/search/home 已于 #1748 删除，表留在库里）
├── routes/                # FastAPI 路由模块
│   ├── browse.py / decks.py / imports.py / review.py / story.py / words.py（known-words / new-words / translate-sentences，#1748 前在 knowledge.py）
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
├── （podcast.py / knowledge/ / audio/ 已于 #1748 删除；以下一行为历史描述，仅供参考）
├── podcast.py             # [已删除 #1748] 播客爬虫（#479）：播客 RSS 直链发现新单集（#497，退役 YouTube/yt-dlp）、每源 auto_process 开关+非自动源只入库元数据（#502，podcast_feeds 表）、转录链 NotebookLM 免费主力+听悟+Whisper 保底、单步异常不中止整链（#510 重排，链式降级，原 #498/#485/#486）、摘要 NotebookLM chat.ask 免费优先+DeepSeek/gpt API 链回退（api 路径内部 DeepSeek 优先省钱，#532；勾了 china-kritisch 的素材跳过 DeepSeek 直接用 OpenAI，#731）、邮件通知+Signal 通知（signal-cli 关联设备，发 Note to Self，#521，二者独立可选、互不影响；消息抬头播客名·星期·日期、链接在末尾，单集日期按 Europe/Berlin 显示，#532）、摘要 table.media 风格（`<p>` 段落+每段首句 `<b>` 加粗总结，#567）+详情页 Regenerate summary 按钮、邮件主题=`播客名 - 单集标题`（查不到播客名只用标题，不要退回死前缀）+ `summary_zh` 开头中文总结（#708 起是 `summary_de` 的**完整翻译**：同段落数、同顺序、同事实，同样 `<p>`+段首 `<b>`，HSK4-5 用词；提示词里德语先写、中文后译，JSON 里 `summary_de` 排在前面；渲染三处——邮件 `podcast._summary_zh_html`、详情页 `app.js._summaryZhHtml` 均"先全转义再放行 `<p>/<b>/<strong>/<em>/<i>/<br>`"，Signal 用 `_summary_to_plain_text` 剥标签；#708 之前的旧条目是纯文本，两处渲染都按空行补 `<p>`；**是增量不是必需**——成功判定只看 `summary_de`，模型漏掉中文总结不能让整集失败）+ **德语摘要就是纯德语**（#979，撤销 #631 的 `pinyin/汉字` 标注和中文公司名）；已泛化为知识库存储层，见 `knowledge/` 包
├── annotate/              # 知识库生词标注分派（#804）：__init__.py 按 languages 的 annotator 字段分派，zh 走 zh_annotate（原样不动），romance.py 是法语/西语实现（entry_forms 精确匹配，零词干还原）+ stopwords_fr/es.txt 功能词表
├── knowledge/             # [已删除 #1748；书阅读器要的 render_html 搬到了 books/html_render.py] 知识库摄取（#650–#655，播客功能泛化，见「知识库」节）：rendition.py（按语言渲染摘要，#804）、youtube.py（字幕摄取）、article.py（正文抽取）、instagram.py（Reel/Post 摄取，yt-dlp 元数据+音频下载，#750）、files.py（上传的 txt/md/pdf/docx 抽文本，#835）、ingest.py（唯一入库管线）、mailbox.py（IMAP 邮件收件）、newsletter.py（已知邮件通讯的发件人注册表+样板清洗，#925）、signal_inbox.py（Signal Note to Self 分享收件，含 text 前缀粘贴正文，#749/#834）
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
├── scripts/               # morning_pregen.py（早晨预生成故事+TTS）、due_check.py（复习收尾提醒定时脚本，#701）、offline_sync_server.py + offline_tts_manifest.py（离线同步，#612）、fsrs_optimize.py（用 review_log 训练个人 FSRS 权重，#629）+ README
├── docs/yaml-format.md    # YAML 词条格式完整文档
├── docs/knowledge-base.md # 知识库功能总体设计（#650–#655 各 Issue 引用的唯一设计说明）
└── data/
    ├── srs.db             # SQLite 数据库（生产版在服务器上！）
    ├── books/             # 上传的 EPUB/PDF 原件（#836，不进离线同步）
    └── tts/               # TTS 音频缓存
```

---
