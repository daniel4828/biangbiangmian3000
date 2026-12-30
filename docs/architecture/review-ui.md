# 复习界面与前端细节

> 从 `CLAUDE.md` 原文搬来（#1739）。改这一块之前先读完本文件；改完的架构决策写回这里。

## 听力提示阶段（#1224）

- 阶段设置在 **Settings 页的「Stages」**（#1232 从复习卡片上搬走：卡片上只留滑块）：勾选启用阶段，用 ↑ / ↓ 调整顺序；至少保留一个启用阶段。设置页没有当前卡片，所以列出全部阶段；非中文卡片复习时自动跳过 HSK 阶段。
- 默认顺序：Show all → HSK 1–6 → New words only → Unsaved words → Hide all。
- HSK N 隐藏 N 级及以下，显示更高级和表外词；仅中文可用。`all_words` 返回每词的 `hsk`。
- #1244：HSK 提示使用 `all_words.hint_hsk`（旧响应回退 `hsk`）。完整词表等级优先；未收录的代词复数（他们等）、词表内动词加给/到/完/过/着/了，按基础词和尾字的最高等级估算。原始 `hsk` 不变，不按单字最低等级猜所有组合词，无法判断的表外词仍显示。已有句子读取时即生效，无需重新生成。
- **西语 CEFR 阶段（#1369）**：A1/A2/B1/B2（stage id 10–13，es 与 fr），规则同 HSK：CEFR N 隐藏 ≤N 级词。词级 `cefr` 由 `lexicon.cefr_from_rank()` 按词频排名近似（≤500 A1、≤1000 A2、≤2000 B1、≤4000 B2、≤8000 C1、其余 C2），取候选原形中最常用的那个；不是官方 CEFR 表。旧的已存阶段配置缺少的新阶段插在默认位置，不排到最后。Settings 的 Stages 列表只显示当前语言标签（`activeLang()`）的阶段（#1372）：中文 HSK、西语 CEFR；↑/↓ 跳过隐藏阶段，并且是**移动不是交换**，否则会顺带打乱另一种语言的顺序。非中文卡的目标遮挡走 `resolveTargetSurfaces()` + `card.word_forms`，否则变位形（ser → eres）永远露出来。
- Unsaved words 按 `word_id` 判断是否已收入词库；New words only 保留现有生词判断。所有阶段继续隐藏目标答案。
- 所有会遮挡文字的阶段默认保留目标词前一个词作为回忆提示；Stages 设置可关闭，浏览器用 `listenHintPreviousWord` 保存。
- 目标词的空格（#1979）：整个词一块柔和的蓝底（`.hint-target-run`，圆角），里面每个字一条加粗的蓝线（`.hint-blank-target`）。每个字一个格子的第一版 Daniel 不喜欢；只加粗下划线的第二版又被改回有底色。
- 浏览器 `listenHintStages` 保存顺序及启用状态；`listenHintState` 保存稳定阶段 ID，兼容旧 0/1/2 默认值。取消默认阶段时使用第一个可用阶段；重新启用可恢复原默认。设置只在当前浏览器保存，且按语言分开（#1426）：`listenHintStages`、`listenHintState`、`listenHintPreviousWord` 三项都存为 `<key>:<lang>`；设置页用当前语言标签页，复习时用卡片语言。无后缀的旧键只作为回退读取（旧设置成为各语言的起始值），不再写入。

## 听力音频加载条（#1809）

- 听力卡的音频（取故事 + TTS 生成）可能要等很久；这期间 `#review-card` 带 `audio-loading` 类：卡片顶部一条 3px 的流动细条，喇叭按钮（`.dock-play-btn`）轻微闪动。卡片内容（统计、日历）照常可见可点，不加遮罩。
- `story-setup.js` 的 `_setAudioLoading(on, url)` 是唯一开关。`playSentence()` 开始加载时打开，`onplaying` / `onerror` / `play()` 被拒时关闭；`_stopSharedPlayback()`（所有播放器的必经点）末尾关闭，`loadCard()` 开头也清一次。
- 同一句还在加载时再点喇叭会被忽略（`_audioLoadingUrl === url`），不会重启加载，也不增加听力计数。
- 故事还在取（`playSentence` 延后调用）时，`loadCard()` 先开条，等取回后 `playSentence` 接手。`prefers-reduced-motion` 下条不动，只显示淡色静态条。

## 音频开头不能被吞（#1987）

- 最后一个声音结束几秒后，系统会让音频输出休眠；蓝牙耳机重新唤醒要一秒以上，这段时间的句子开头听不到。`static/js/audio-awake.js` 的 `audioAwake` 在复习视图里用一个听不见的音保持输出（增益不能是 0：Chromium 收到全零会停掉输出）。
- 冷启动后 `playSentence()` 和整篇播放先等 `audioAwake.ready()`（最多约 1.5 秒，期间显示加载条）；已唤醒时返回 `null`，同步播放，不能改成总是 `await`（会丢掉用户手势）。
- 离开复习、页面隐藏或 3 分钟没有朗读时停止。iOS 不启用，否则会一直压住其他应用的音乐。
- `_unlockAudio()` 不得替换正在播放或加载的句子，否则一点屏幕朗读就断。

## 主界面主题（#1271）

主界面顶栏的 `System / Light / Dark` 原生选择器在所有视图和手机上可用，默认跟随系统。`static/theme.js` 在样式表之前同步执行，把 `localStorage.theme` 的选择解析为根元素 `data-theme` 和 `color-scheme`，避免首次渲染闪白；只有选择 `System` 时才响应系统配色变化。存储不可用时仍允许当前页面切换。

`style.css` 的深色语义变量覆盖背景、卡片、文字、表单、日历及提示色；图表和词汇状态保留原有可区分的色板。内嵌词典变量跟随主界面，独立 `/dict` 页面继续跟随系统。主题逻辑不依赖 `app.js`，行为测试运行 `node --test tests/theme.test.cjs`。

## 信息区块的盒子（#1927）

- 卡片背面和词条详情里的每个区块（Word Analysis、Etymology、Conjugation、Inflection、Notes、Examples、Relations）是一个 `.info-box`：标题是盒子的顶栏，正文在下面；收起时只剩顶栏，空区块靠 `:empty` 隐藏。
- 外层 `#review-vocab-panel` 就是那张卡片。窄屏时 `placeWordBox()` 把单词框放到面板顶部，单词和区块连成一张卡，句子单独在上面；≥1100px 三栏布局里单词框留在中间栏。Edit / ↺ 图标按钮在单词框右上角（以前在最底部，要滚很远）。变位表贴边显示，避免盒子套盒子。新区块照样加 `class="info-box"`。

## 首页牌组行（#1904）

- 牌组行的高亮是四角圆角、行间没有分隔线。两者不要混用（圆角高亮配分隔线会显得上圆下方）。
- 首页的「重新生成故事」按钮用 `uiIcon('rotate-ccw')`，不用文字符号 `↺`：按钮继承应用字体，文字符号的大小会随字体变。图标按 iOS 的 `↺` 描出来（小圆、顶部开放式箭头、线宽 1.7），Daniel 不喜欢 Lucide 的大圆方角箭头，不要换回去（#1913）。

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

## 桌面侧边菜单按钮（#1496）

顶栏左侧 ☰ 在所有屏幕宽度下可见，点击复用 `toggleSideMenuCollapsed()`：桌面 ≥1000px 折叠/展开常驻菜单并保存 `sideMenuCollapsed`，与 ⌘B 一致；窄屏保持抽屉开关行为。即使桌面菜单已收起，也可通过按钮进入 Settings。

## 复习语速按语言保存（#1700）

复习卡上的语速滑块（☆/★）默认值按语言分开：`localStorage` 键 `reviewTtsRate:<lang>`，语言取当前卡片（`currentCardLang()`），每张卡在 `showFront()` 时按该卡语言重置。无后缀的旧键 `reviewTtsRate` 只作回退读取，不再写入（同 #1426）。知识库/听读播放器的语速（`knowledgeTtsRate`）不受影响。测试 `tests/review_rate_lang.test.cjs`。

手机复习页（宽度小于 600px）在播放按钮左侧另有悬浮滑块（#2016），与菜单共用显隐设置和语速。拖动即时生效，按图钉保存当前语言的默认速度。

## 复习语速控件（#1702 → #1704）

⋯ 菜单里的「Playback speed」项 `#review-rate-btn`（显示当前值 `#review-rate-pct`，与已存默认值不同时变色；#1783 起，之前是卡头的药丸按钮）。点开是速度选择器 `#review-rate-picker`（`story-setup.js` 的 `_rrp*`，照搬 lernapp 播放器的 `speedPicker()`）：大号数值、横向刻度尺（0.5–2，0.05 吸附，手指滑/鼠标拖/方向键）、圆形快捷键 0.75/0.9/1/1.25/1.5、`☆ Save as default (LANG)` 存当前卡片语言的默认值（#1700）。改动立即生效，点外面或 Esc 关闭，卡片隐藏语速时自动关闭。快捷键 `nudgeReviewTtsRate()` 不变。（#1776 起位置和显隐变了，见下一节。）

## 卡片头部（#1776）

- R/L/C 三个圆圈（`#review-cat-row`）已去掉。左上角只显示当前卡片的类别字母 `#card-kind-tag`（`renderCardKindTag()`，`review.js`）；该类别卡片被暂停时字母划线并变淡。暂停/恢复仍走快捷键和 `toggleReviewCat()`。
- 「再听一遍」不在卡头（#1783）：底栏的喇叭图标按钮 `.dock-play-btn`，不显示次数。正面 `#meta-play-btn` 在 Show Answer 右边（只在 Listening 显示）；背面 `#back-play-btn` 在 Easy 右边（`.rating-row` 是 `repeat(4,1fr) auto`）。「New sentence」🔄 在底栏最左边。
- 重组句子空位里的德语提示 `.wb-skel-blank.wb-de-hint` 用正文色 75%、15px、不斜体（以前是边框色 `--line-soft`，深色下看不清，#1783）。
- 卡片背面不再有「Note for next time」输入框和「🔬 Scheduler」按钮（#1783）：Scheduler 在 ⋯ 菜单（Shift+S 不变）；note 输入框删了，`rate()` 找不到 `#next-note-input` 就不发 `next_note`，已存的 note 保持不变。
- 顶栏右上角是 Undo `#undo-btn`（#1785，SVG 图标；手机上只有图标、常驻，不再是评分后浮出的小条）。原来的「↺ 重新生成故事」`#header-regen-btn` 已删除，重新生成在首页做。
- 正面不再有 ASCII 小猫（`#front-mascot`、`mascotClick()` 已删除，#1787）；重听用底栏喇叭。右侧词汇面板 `#review-vocab-panel` 正面隐藏，翻面后才显示。
- 学习步骤里还没到期的卡（`learning_soon`）显示为红色 learning 数字右下角的小下标（`.n-soon`，#1789；以前是时钟图标 + 数字）。没有等待的卡时也显示 `0`（`.n-soon-zero`，更淡），这样布局不跳。顶栏总数用 `.cnt-lrn-row` 把数字和下标放在同一行。
- 目标词（`.sentence .hl`、`.answer-correct .hl`、`.answer-user .hl`）用蓝色 `--blue-ink`（正面的目标空位 `.hint-blank-target`、`.cloze-blank` 也是，#1789），和红色强调色、绿色正确答案区分（#1783）。
- 语速在 ⋯ 菜单里（见上一节），是否出现由 `localStorage.reviewSpeedControl`（本设备）控制：所有者/单用户模式默认开，其他成员默认关；在 Settings → Review 的 “Playback speed on cards” 切换；卡片不能听时这一项也隐藏。快捷键调速不受影响。
- ⋯ 菜单里的「Deck options」（#1912，`openCardDeckOptions()`，`story-setup.js`）打开当前卡片所在叶子牌组的类别（调度）弹窗，和首页类别胶囊上的齿轮是同一个（`openOptions(card.deck_id, card.category)`），不是本次复习的牌组。调度参数按「语言 × 类别」存储，所以改动对该语言的所有牌组生效。父牌组的弹窗没有调度字段，不要改回打开父牌组。🌐 多语言会话里用牌组自己的语言。快捷键 `o` 打开同一种类别弹窗（传的是本次复习的牌组和当前卡片的类别）。

## 「译」浮动按钮 / gloss-on 整块德语翻译模式

removed in #1758（按钮 `#gloss-toggle-btn`、Option 键、左滑、`/api/translate-sentences`、`sentence_translations` 缓存的读写代码均已删除；表本身留在 schema.sql）。点词查义（`.gloss-word` / `.tap-word`）不受影响。

## 重组句子翻译常驻（#1494）

翻译按钮（翻译图标，正面和背面，快捷键 t/u）记住最后一次选择（`alwaysTranslation` localStorage）：点开 → 以后的卡一直显示翻译；再点关 → 以后的卡一直不显示。原来单独的 👀「常驻」按钮已于 #1844 删除。没有翻译时不显示按钮。

拼音按钮（`拼音`，中文卡背面，快捷键 p）同样记住最后一次选择（`alwaysPinyin` localStorage，#2008）：点开 → 以后的卡一直显示拼音，再点关 → 一直不显示。正面按 p 不起作用。每个汉字上方用 data-py 显示拼音，分词完成后重新标注，避免拆散可点击的词。复习词条、详情和点词菜单的扬声器复用句子播放器，只读单词，不计入听句次数。

## 设置页结构（#1761）

- **Languages 页**（`static/js/settings.js`）：顶层只有一个 `languages` 页，里面列出 Chinese / Spanish / French，每种语言一个子页 `lang-zh` / `lang-es` / `lang-fr`（`pages` 里带 `parent: 'languages'`；设置首页的列表跳过带 `parent` 的页，子页的返回按钮回到父页；搜索仍遍历所有页）。每个子页的面板顺序：Language（开关，中文不可关）、Voice、Daily card target、Card priority per word、Hint stages，然后是语言专属内容——中文：Kontextsummary；西语：Tense of the day + 动词面板；法语：动词面板。`_langPageHtml(lang)` 生成。
- 从别的页搬走的：Review 页不再有每日目标/同词卡优先级；Cards 页不再有 Hint stages；Stories 页不再有 Kontextsummary。Hint stages 的函数（`review.js`）带可选 `lang` 参数，默认 `activeLang()`。
- **全部自动保存，没有 Save 按钮**：设置页的输入在 `onchange` 时保存（日界线、动词槽位权重、Ask AI 提示词（失焦保存）、早晨预生成）。牌组选项弹窗（`tools.js`）：弹窗内 `opt-*` 控件的 `change`（立即）/`input`（600ms 防抖）触发 `_scheduleOptionsSave`；`_collectOptionsJob()` 同步快照所有字段（`closeModal()` 会清空 `opt*` 全局，而保存可能还在跑），`_sendOptionsJob(job)` 只读快照、按顺序发送；`closeModal()`、`switchPreset()`、`setDefaultPreset()` 先 `_flushOptionsSave()`，没有改动就不写。预设下拉（`#opt-preset-select`）不触发保存，它自己走 `switchPreset`。关闭弹窗后若保存过才刷新牌组树。
- **窄屏（<1000px）没有顶栏**（`mobile.css`，`body.has-tabbar:not(.review-open) header`）：header 只剩浮动控件（搜索、任务指示、同步）。设置首页底部原有的 More 区块（侧边菜单入口的重复）已按 Daniel 要求删除：Account 在设置列表里，Sign out 在 Account 页底部；其余入口只留在电脑宽度的侧边菜单，不要再加回来。复习中的紧凑顶栏不变。头部语言标签（`#header-lang-tabs`）已删除，`_renderHeaderLangTabs()` 只剩 `_applyLangTheme()`。
- **主屏幕 App 顶部模糊由 `#top-edge` 关闭**（#1894，`index.html` + `mobile.css`）：它是一个真实的全宽 fixed 元素，让 iOS 把状态栏填成纯色并停用模糊。不要改成伪元素、高度不要低于 11px（指状态栏以下部分）、不要设 `black-translucent`、顶部中央不要放窄的 fixed 元素盖在它上面，也不要再用不透明条遮挡。

## AI 用量页（#1859）

- 设置里的 **AI usage** 页（`static/js/usage.js`，仅管理员；侧边菜单也有入口，People 页的「AI share today」面板下有链接）。数据来自 `GET /api/admin/usage?range=window|today|7d|30d[&account=]`；限额用 `PUT /api/admin/usage-limits/default|<id>`（只有所有者，空 = 默认）。
- 页面状态全在 `_usage` 里，每个面板有自己的容器，加载时不重画整个设置页；只认最新一次请求的回答；`refreshing` 时 5 秒后自动再读一次（限额编辑器打开时不读）。
- 堆叠条各段之和**永远不超过** `used_pct`（按人份额是估计值，超出时按比例缩小）。超过 6 个账号时小的并入 Others。百分比一律指「一个 5 小时窗口的份额」，长时间范围可以超过 100 %。
- 样式在 `static/mobile.css` 的「#1859 AI usage」块（前缀 `.usage-`）。

## 键盘高度 `--kb-offset`（#1866）

- 复习底栏（Show Answer / 评分）、Undo、重播和搜索边缘标签在手机上是 `position: fixed`，`bottom` 取决于 `--kb-offset`。
- 它只由 `_keyboardInset()`（`static/js/review.js`）计算：没有聚焦的文本框就是 0；超过屏幕高度 75% 的值直接忽略。
- 焦点变化、回到前台、换新卡和翻面时都会重新计算。
- 原因：iOS 有时报告错误的 viewport 高度（后台时是 0），之后又不再发 `resize` 事件，所有按钮会被推出屏幕并一直停在那里。
- 触屏（`pointer: coarse`）上页面不自动聚焦输入框，否则键盘会遮住卡片；页面自己发起的聚焦一律用 `autoFocus(el)`（`static/app.js`），用户点按钮主动打开的输入界面（搜索、加词、Ask）仍直接 `focus()`。

## 全站界面规则（#1943）

新功能也按这些规则做，拿不准时宁可少放东西。

- **没有彩色左边线。** 状态用文字表示：Browse 的行不再有色条，只在 All 列表里用灰字写出非 Active 的状态，Leech 用红色徽章；存档里只写出 Again / Hard。
- **徽章只给例外**（Leech、Disabled）。普通状态是灰色文字。设置项只在「仅本设备」时标 `This device`（`_scopeTag`），账号级是默认情况，不标。
- **屏幕上同时只有一个弹窗**（`static/js/dialog-steps.js`）：从弹窗里打开的弹窗会把下面那个藏起来，关掉后回到它，焦点也回去；Esc 只关最上面一层。🔴 新弹窗要登记进 `DIALOG_REGISTRY`（运行时创建的进 `DIALOG_DYNAMIC`），能用 Esc 关的再加进 `dialogCloseTopChild()`。用 `showConfirm` / `showPrompt`，不用原生 `confirm()`；按钮写动作（Rename、Revoke），不写 OK。
- **整行可点**：`<div data-row tabindex="0" onclick=…>`，Enter / 空格由 `loader.js` 统一处理；行内按钮自己 `stopPropagation`。开关行用 `<label class="keymap-row keymap-row-toggle">`。首页牌组行点空白处等于点名字（`_rowClick`）。
- **加载时用骨架**，标记与真实行相同（`.sk-row`、`.sk-line`；设置页用 `_settingsSkeleton(n)`），150 ms 后才出现。图表先占好高度。
- **按钮文字变化时先 `holdWidth(btn)`**，宽度不跳。
- **桌面侧边菜单**：普通文字行，没有强调项（旧的 Add 按钮已删除，手机底部标签栏换成 Dictionary → `/dict`），当前页 `aria-current`。z-index 90，低于所有弹窗（≥97）；≥1100px 的复习三栏会随菜单缩窄。
- 说明文字只写标签看不出来的内容，不写「自动保存」这类话。

## 动效规范（#1951）

时长和缓动只用 `static/motion.css` 里的变量（`--dur-press/hover/icon/pop/tab/modal/layout/page/exit`、`--ease-out/in/in-out`），函数在 `static/js/motion.js`。Mac 和 Android 的主界面就是网页，自动跟随；`/quick`、`/dict` 也加载这两个文件，`/translate` 只加载 CSS。

| 需要什么 | 用什么 |
|----------|--------|
| 变化的数字 | `rollNumber(el, value, animate)`；`textContent` 立刻是新值，只动变化的数位 |
| 运行时创建的菜单 / 浮层 | 定位后 `motionOrigin(menu, 触发元素)`，关闭用 `motionRemove(el)`，不用 `.remove()` |
| 用 `style.display` 显隐的菜单 | 把选择器加进 `motion.css`「Static menus」 |
| 弹窗 | 登记进 `DIALOG_REGISTRY` 就有进出动画 |
| 分段按钮、标签 | 每次重绘后 `motionTabs(container, key)` |
| 删除列表行 | 服务器确认后 `await collapseRow(row)`，再移除或重绘 |

- 🔴 判断弹窗是否打开用 `dialogIsOpen(el)`，不要看 `getComputedStyle(el).display`：淡出期间它还不是 `none`。
- 🔴 关闭弹窗时不要清空或重置内容（淡出时会看到），在下次打开时做。
- 进出动画用独立属性 `scale` / `translate`，不用 `transform`：很多弹窗靠 `transform` 居中。
- 滚动数字用 `clip-path`，不用 `overflow: hidden`（会改基线）。复习里第一张卡不滚动，评过分以后才滚。
- 不支持 `@starting-style` 的浏览器直接显隐。`prefers-reduced-motion` 的总规则在 `motion.css`；JS 动画用 `motionReduced()` 判断。
- Mac 原生（`Motion.swift`）：词典和翻译窗口只有进入动画，关闭是立即的，否则关闭后马上打的字会丢。提示和划词图标进出都有。遵守「减弱动态效果」。
- Android 原生：只有错误页淡入淡出，其余都是网页。
中文组句正面在翻译旁另有 Pinyin 按钮，独立记住 bankPinyin。按原句位置给已显示的汉字和打乱的词块标注读音，目标空格不显示答案。
