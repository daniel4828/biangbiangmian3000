# 故事生成、跨语言复习、Archive、加星句子

> 从 `CLAUDE.md` 原文搬来（#1739）。改这一块之前先读完本文件；改完的架构决策写回这里。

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
- **每种语言一套调度预设（#806）**：`_ensure_lang_preset()` 在某语言首次建牌组时复制默认预设，命名为牌组树根（`Français`/`Español`），对应关系存在 `lang_presets`，可以改名（#1900）。**中文仍然走 `_ensure_default_preset`，绑定一个字节都不许动**（preset id=2，见 #629 的教训）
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

只有多种语言时才显示 All 行（#1890；只有一种语言时直接点该语言行）。主页点 **All** 先弹出选择框 `#all-start-modal`（`review.js` 的 `openAllStartChoice()` / `confirmAllStart()`）：
- **✨ New story**：原行为（今天已有统一故事就直接用，没有就打开故事设置）
- **♻ Use existing sentences**：零故事生成。`GET /api/story/{deck_id}/unified/existing?lang=` 对 `_get_cards_for_story()` 的每张卡取 `get_latest_sentence_for_word()`（按 `generated_at` 倒序，所以今天生成的优先，否则用以前的），拼成虚拟故事（`id: null`，`existing: true`），**不写库**。没有句子的卡只显示单词
- 前端标志 `_existingSentencesSession`：开着时 `loadCard` 的异步补句跳过 `/api/story/.../unified`（那个端点会生成故事），直接走 `/api/sentence-for-word`；其它入口（`startReview`、`startReviewUnfinished`、`startReviewMixed` 不带 existing）都会复位它
- `get_latest_sentence_for_word()` 排除旧 Folgesätze 行（`followup_word_id`）
- Again 单句重生成照旧（那是另一个功能）。测试 `tests/test_all_existing_sentences.py`
- **记住当天的选择（#1728）**：选过一次后，当天再点 All 不再弹框，直接按同样方式开始。存 `localStorage.allStartChoice` = `{day, existing}`，`day` 是 now−4 小时的本地日期（`_ankiDayKey()`，对应默认 4 点日界）；次日自动失效。设置 → Appearance → Home page「Remember All choice for the day」（`allStartRemember`，默认开；关闭时清掉已存的选择）。测试 `tests/all_start_choice.test.cjs`
- **All 行的 L/R/C 胶囊（#1728）**：只有一种语言时不显示 All 行（#1890）；多语言时是 `_allMultiCatPills`，点击走 `startReviewMultiCat` = 单类别的 🌐 会话（`startReview(..., multi=true)`），计数 = 各语言 `lang_cat_counts` 之和；这些胶囊没有 ⚙/↺（它们会同时作用于所有语言），只有 ⚡ 速度模式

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

## 句子没有德语翻译（#1939）

现象：`sentence_de` 为空，或其实是中文原句（只改了标点）。原因：谷歌有时原样退回，而 `translate_batch` 失败时的约定是退回原文。
处理：① 生成时 `translator.translate_sentences` 识别并补译（google-json 单句，再走 AI），仍失败存 ""；② 读取时把回声翻译当空（`database/stories.py`）；③ 卡片出现时 `POST /api/story-sentence/{id}/translation` 补译并写回。
