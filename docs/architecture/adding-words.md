# 数据导入与界面内加词

> 从 `CLAUDE.md` 原文搬来（#1739）。改这一块之前先读完本文件；改完的架构决策写回这里。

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
- **重置哪些卡由 Daniel 选**（#1923）：确认框（`confirmExistingWord`，词典/加词框/词条详情/词点击面板共用）列出 Creating / Listening / Reading，默认全选；全选时不传 `categories`（被关闭的类别照旧一起搬），否则只重置所选，其余保留牌组和进度。词点击面板里已有词条的词也有 T / T+1，走 `moveWordToDay()` → `/api/words/{id}/to-day`（按 id，不按词头字符串，避免变位形触发付费生成）。没有任何卡的词（只作为别的词的组成部分）直接建卡（`added`）；卡全在回收站 → 409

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
