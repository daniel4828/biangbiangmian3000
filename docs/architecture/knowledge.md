# 知识库、信箱、生词标注、书籍阅读器

> 从 `CLAUDE.md` 原文搬来（#1739）。改这一块之前先读完本文件；改完的架构决策写回这里。

> 🔴 **已于 #1748 移除**：知识库、播客、信箱、Signal/邮件入口及其摘要/rendition 代码已全部删除（表和数据留在库里不动）。书籍阅读器（`books/`、`routes/books.py`、`static/js/books.js`、故事的 book 模式）已于 #1748（D13）一并移除，`book*` 表和数据留在库里不动；旧的 book 故事仍可显示，单词 Again 重生成退化为普通句子。仍然保留的只有生词标注（`annotate/`、`zh_annotate.py`）。下面的文字仅作历史参考。

## 知识库（Knowledge Base，#650–#655）

- **Spotify 单集分享（#1238）**：网页加链接、Signal Note to Self、邮件 URL 都走 `knowledge.ingest.ingest_url` → `knowledge/spotify.py`。支持普通、国际化、embed 单集地址及 `spotify.link`（只允许跳转到 Spotify）；节目/歌曲地址明确拒绝。
  - 公共 embed 元数据识别节目与单集；先查已有 RSS，再查 Apple iTunes podcast 目录。RSS 节目名和单集名严格匹配，日期/时长交叉检查，拒绝歧义；只用完整 RSS enclosure，不用 Spotify preview 或加密音频。没有公开 RSS 的独家/下架/旧集会给出明确错误。
  - 使用 RSS GUID 去重，保留原 Spotify 单集链接；不自动订阅节目、不在导入时调用付费 AI。`kind=podcast`、`platform=spotify`、`author=节目名`，之后复用现有转录、摘要与通知链。
  - `process_required` 让三个分享入口继续处理 pending/error/no_transcript 的已有单集；已完成或正在处理的单集不重复执行。邮件导入后直接处理，不等前端按钮。

**#1393 起每日推荐默认关闭**（设置 → Appearance → Home page，`localStorage.homeDiscovery`）；主页导航按钮移到左侧菜单 `#side-menu`（`_SIDE_MENU_ITEMS`，桌面 ≥1000px 常驻，手机 ☰ 或左边缘右滑打开）。首页推荐（#1212）：`GET /api/home-discovery?tz=<浏览器 IANA 时区>` 通过 `database/home.py` 只读选择当天《声动早咖啡》（按订阅源标题、作者或单集标题识别，发布时间换算为当地日期，无当日节目明确留空）。首页功能按钮上方显示入口，点击复用 `openKnowledgeItem(..., 'fulltext')` 和 `doStartListen()`。当地 10 点起每两小时显示三条可阅读且未归档的知识库内容；按日期稳定洗牌、来源和类型交错，按时段前进三条，库不足时显示实际数量。当天播客不在推荐中重复。`static/home-discovery.js` 每分钟及窗口重新获得焦点时刷新首页；不新增定时任务、AI 调用或数据库写入。听读生成仍由用户点击触发现有流程。

播客爬虫（#479）泛化成一个统一的知识库：播客单集、YouTube 视频、报刊文章三类素材走**同一条流水线**（获取 → 转录/正文 → 中文+德语摘要 → 生词标注 → 通知 → 造卡）。（旧的总体设计文档 `docs/knowledge-base.md` 已于 #1752 删除，见 git 历史。）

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

## 书籍阅读器（#836）— 已于 #1748（D13）移除，以下仅作历史参考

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
