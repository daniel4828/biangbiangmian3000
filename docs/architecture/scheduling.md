# 调度、队列与每日补充

> 从 `CLAUDE.md` 原文搬来（#1739）。改这一块之前先读完本文件；改完的架构决策写回这里。

## 与经典 Anki/FSRS 的差异（#1750）

BBM 在 FSRS-5 之上有几条 Daniel 多年调出来的自定义规则。每条都能关掉，牌组选项里有 ⓘ 说明（写明"不是经典 Anki 的一部分"）。

| 规则 | 作用 | 开关 | 站长默认 | 新账号默认 |
|------|------|------|----------|------------|
| Hard = 固定天数 | 学习/重学中按 Hard 回来的时间是 N 天而不是几分钟 | 预设 `learning_hard_1d`（天数 `learning_hard_days`） | 开 | 关 |
| Good 折中 | Hard 与 Good 都显示 1 天时，Good 提前毕业到 Hard 与 Easy 之间 | 预设 `learning_good_compromise`（百分比 `learning_good_compromise_pct`） | 开 | 关 |
| 吸血鬼卡（leech）阈值 | 复习卡遗忘 3 次、学习中 Again 6 次即标记并暂停（经典 Anki 是 8） | 预设 `leech_threshold` / `learning_leech_threshold`（`enable_learning_leech`） | 3 / 6 | 8 / 8 |
| 同词卡片间隔 | 同一个词的不同卡（读/听/写）至少隔 `sibling_separation` 天或新间隔的 `sibling_factor` 倍（经典 Anki 只是当天 bury） | 预设 `sibling_separation` / `sibling_factor` | 3 天 / 0.2 | 不变（3 / 0.2），可在选项里调 |
| 每日目标补充 | 到期卡不够时从 Leech 和 ★ List 补卡 | 应用设置 `daily_target_enabled`（中文是原键，其他语言带语言后缀，默认本来就关） | 开 | 关 |
| 学习步骤里的短期记忆 | FSRS-5 标准做法，没有开关 | — | — | — |

- 毕业观察期已删除（Daniel 2026-12-21）：学完步骤直接变复习卡；旧的 probation=1 卡不改数据（init_db 不许改卡片行，见 owner_adoption），调度器忽略这个标记，它们按普通学习/重学卡处理，下次 Good/Easy 就毕业为 review，`cards.probation`/`deck_presets.enable_probation` 两列保留但不再使用。
- **新账号默认只在"新建的非站长账号数据库第一次初始化"时写入**（`database/core.py` 的 `_apply_classic_defaults`，判断依据是初始化前没有 `deck_presets` 表）。已有数据库一律不改写，站长数据库和单用户模式也不变。
- 之后新建的预设（`database/presets.py` 的 `default_preset()` / `insert_preset()`）和语言预设（`_ensure_lang_preset`，克隆默认预设）会沿用该账号默认预设里的这几个值，所以成员账号继承经典值、站长继续得到现有值。
- 内置 "Anki Default" 预设的学习步骤笔误 `"11m 10m"` 已改成 `"1m 10m"`，只影响新建的预设；已有数据库不动。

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
- #1885：复制预设一律用 `database.clone_preset`（一个事务里复制 `deck_presets` 除 id/name/is_default 外的所有列，加上全部 `preset_category_overrides`；按 `PRAGMA table_info` 通用处理，新列自动带上）。命名规则在 `check_preset_name`：只要求不能为空、不分大小写不能重名——任何预设都可改名（#1900）。非默认语言的默认预设记在 `lang_presets(lang, preset_id)` 表里（中文仍用 `is_default`），不再按名字查找；两种语言可以共用一个预设。表首次创建时按根牌组名（`Español`、`Français`）回填一次，之后永不回填；`_ensure_lang_preset` 缺行时克隆默认预设，重名则叫 `Español 2`……。除最后一个外任何预设都可删（`database.delete_preset(id, replacement_id)`，一个事务）：被任一牌组（含垃圾桶里的）、默认标记或语言默认使用时必须指定替代预设，这三样一起转过去；指向它的类别绑定一律删除（回到语言默认），它的类别覆盖一并删除。`_ensure_presets` 只在预设表为空时种 `Default`，只在既没有同名行又没有默认预设时种 `Anki Default`——改名后重启不会再重建（否则会出现两个默认行）。
- #1924：选项弹窗的「Change other decks too」只把**本次改过的字段**（和弹窗加载完时的值比较）写进勾选的预设（`database.apply_to_presets`，`POST /api/presets/apply`）。影响整个预设：这些字段的类别覆盖会一并清掉，否则覆盖会盖住新值。列表里可能含当前预设：类别模式下顶部字段只存成本类别的覆盖，该预设的其他类别还没改；牌组模式下非中文的类别开关存进语言预设，牌组自己的预设没改。按类别的 queue mix 和新卡顺序不属于预设，不包含在内。#1931 起这一页占满整个弹窗（`.modal-box` 上的 `applying-others` 类），改动列表里的旧值来自 `_optBaselineText`。

### 状态机
`new` → `learning`（学习步骤）→ `review`（毕业）；`review` 评 Again → `relearn` → 完成步骤后回 `review`。

### 学习/重学阶段（步骤制；默认 learning_steps=`1 10` 分钟，relearning_steps=`10`）
- **Again** → 回 step 0
- **Hard** → `learning_hard_1d` 开关（默认开）：任意步一律延迟 `learning_hard_days`（默认 1 天，可为小数）——让半记住的卡明天再现；开关关闭时用 Anki 经典行为（步骤均值/×1.5）
- **Good** → 推进一步；最后一步 → 毕业
- **Easy** → 立即毕业
- **1 天按钮碰撞（#1242）**：学习/重学时若 Hard 与原本的 Good 都显示 1 天，且 Easy 至少 3 天，Good 提前毕业，落在 Hard（1 天）到 Easy 毕业天数之间的百分比位置：每个预设可配 `learning_good_compromise_pct`（默认 35%，#1376，偏向 Hard），`good = round(1 + (easy-1)·pct/100)`，夹在 2 天与 easy-1 天之间；预设开关 `learning_good_compromise` 关闭则完全不碰（Good 照旧）。例如 `1d / 1d / 13d` 变为 `1d / 5d / 13d`；实际随机浮动后的 Good 仍至少 2 天，且短于 Easy 的基础天数。其他步骤照旧。
- **短期记忆（#470）**：FSRS 开启时，步骤阶段每次作答都更新 S/D——新卡第一次作答即播种，之后 Again ×0.50 / Hard ×0.84 / 推进步骤的 Good ×1.41（短期公式 w17/w18）；毕业间隔与按钮预览因此随作答历史自适应（先 Again 再 Good ≈ 1 天，纯 Good 仍 ≈ 3 天）。#1975 起毕业那次作答也更新 Difficulty（之前只升不降），Stability/毕业间隔不变；训练脚本同日作答也更新 Difficulty。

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

### 评分事务、操作 ID 与持久撤销（#1748，T20–T22）
- 一次评分（`POST /api/review`）的所有写入——备注、卡片、`review_log`、难词标记、变位记录、同词兄弟卡的推开/埋藏、操作记录——在一个 `database.transaction()` 里：要么全部保存，要么全部不保存。变位记录放在 SAVEPOINT 里：它失败只回滚它自己，词汇评分照常保存（响应带 `conj_error`）。内存队列更新（`after_review`）和「Again 后台重新生成句子」只在提交之后做。调度算法本身没有改。
- 事务内 `get_db()` 返回共享连接的代理：`commit()`/`close()` 是空操作，`rollback()`/`executescript()` 会抛错；事务靠 ContextVar，别的线程不受影响。
- 客户端每次评分带 `op_id`；网络重试同一个 op_id 只评一次（响应里 `replayed: true`）。`card_version`（`state/due/step_index/repetitions/lapses/last_review` 的指纹，每张复习卡的 `version`）不符 → 409 `stale_card` 并返回当前卡（两个标签页同时复习同一张卡）。
- 撤销记录存在 `review_operations.undo_json`（评分前整张卡的相关列含 `learning_again_count`、难词标记、`next_note`，日志 ID，变位撤销记录，被推开/埋藏的兄弟卡的原 `due`/`buried_until`），重启不丢；`client_session` 限定到浏览器标签页；每个库只留最新 200 条。该卡之后又被评分过则拒绝撤销（409 `card_changed`）。表在各账号自己的库里，不含账号列；表是纯新增，旧代码可直接运行。

### 预备 Good 的下一张卡（#1940）
- 显示一张卡时，前端在后台请求 `GET /api/review/peek`：服务器在一个**一定会回滚**的事务里真的走一遍评分（`_review_writes` + `_advance`），内存队列用 `QueueManager.snapshot()` 的副本，所以什么都不保存、不启动后台任务。它复用真实评分的代码，不要另写一套「猜下一张」的逻辑。
- 按 Good 且预备结果可用时：立刻 `loadCard(下一张)`，评分作为 `_bgRating` 在后台提交。其他按钮、预备结果没到、下一张是同一张卡或**同词兄弟卡**（会被这次评分改动，`version` 不可靠）→ 走原来的路径。
- 服务器真正给出的下一张可能不同（例如期间有学习卡到期）：继续显示已经显示的那张，只更新计数。后端接受任意顺序的评分，另一张随后就到。
- 保存失败：断网 → 保留任务，用同一个 `op_id` 自动重试，下一次评分、撤销、换句子都要等它；其他错误或 409 → 提示「没有保存」，那张卡仍在队列里，会再出现。
- 评分在途时 `window._ratingBarrier` 有值，`shared.js` 的 `api()` 会先等它（最多 5 秒），这样首页计数等请求看到的是已保存的状态。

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

### 每日新卡上限的三个范围（#1942）

像 Anki 的 Daily Limits（Preset / This deck / Today only）：牌组 ⋯ → Options 和首页语言行 ⚙ 里有「New cards per day」表格，每个启用的类别一行。**生效值 = Today only ?? This deck ?? All decks（预设，含类别绑定和类别覆盖）**。代码在 `database/new_limits.py`，表 `new_card_limits(scope, category, deck_limit, today_limit, today_date)`，接口 `GET/PUT /api/new-limits`。
- `scope`：`deck:<id>`，或 `lang:<代码>`（首页「中文」「Español」行不是牌组，是 All 按语言过滤）。类别叶子（`X · Listening`）用父牌组 X 的值，因为界面上只看得到 X。`today_limit` 只在 `today_date` 等于当前 Anki 日时有效，不需要清理任务
- 覆盖值直接替换原来读预设的地方：`get_preset_for_deck(id, category)` / `_get_presets_bulk(ids, category)`（带类别时）、`lang_new_remaining`、`count_due_all_decks`、`daily_target._caps`。界面要显示预设原值时用 `new_limits._preset_number`，不要用 `get_preset_for_deck`
- **母牌组是闸门**：`NewCardGates` 找出从会话根牌组到叶子之间所有自己设了值的牌组，今天已学的新卡从余量里扣。闸门在叶子上限之后、语言上限和根上限之前套用，所以只会减少，不会让子牌组多给。没有自己设值的中间层牌组照旧不限制
- 直接学子牌组时不受母牌组的值限制（同 Anki 默认）；语言总上限（有绑定的类别、非中文语言）照旧到处生效
- 只有一个叶子的会话平时走 `get_due_cards`；上层有闸门时（`has_new_gates`）改走 multi 分支。multi 队列的缓存键含根牌组，因为闸门取决于从哪里打开
- 类别 ⚙ 里的 New / day 被语言行的值盖住时，下面显示一行提示（避免 #1597 那种「改了没反应」）
- 没有设置任何值时每次只多一条空表查询。测试 `tests/test_new_limits.py`、`tests/new_limits_ui.test.cjs`

### 按类别一键重置为新卡（#1715）

**界面按钮已于 2026-12-15 按 Daniel 要求移除**，后端接口保留。原为类别 ⚙ 底部「Reset to new…」：把某语言某类别所有 learning/review/relearn 卡重置为新卡（字段同 `reset_word_to_new`，牌组不变，due=今天，`review_log` 保留）。**不动** suspended（手动、leech、各种闸门）和 `Saved` 牌组。`GET /api/category-reset` 预览张数，`POST` body `{expected:N}` 与当前张数不一致 → 409，什么都不写。不可撤销，所以前端先显示张数再 `confirm()`。测试 `tests/test_category_reset.py`

## 同词多卡同天到期：谁保留（按语言设置）

一个词（或西/法语动词 + 它的形态卡，#1553）有几张卡同一天到期时，只有一张留在当天，其它被埋到明天。原来固定是 listening → reading → creating（creating 总被挤走）；现在由 `database/sibling_priority.py` 决定，**默认所有语言 Creating → Listening → Reading**（Daniel 2026-12-14），设置页 Review →「Card priority per word」可按语言改（`app_settings.sibling_priority`，`{"zh": "creating,listening,reading"}`；`GET/PUT /api/sibling-priority`，PUT body `{lang, order:[…]}`，非法 400）。
- 排序键 `sibling_rank()`：① learning/relearn 永远优先（学习步骤里的卡不被挤走）② 语言的类别顺序 ③ review 先于 new ④ 卡片 id。**类别顺序压过 review/new**：新的 creating 卡也会挤走到期的 listening 复习卡
- 用到的地方：`_get_virtually_buried_word_ids`（故事词表）、`count_due_deduped`（父牌组角标）、`get_due_cards_any_cat` 里的 `_drop_outranked_siblings`（All/语言行混合会话只给赢的那张；只丢赢家预设真会埋的状态，保留 #1395 不规则动词例外）、`daily_target` 的可用估计
- 单类别会话（点 L/R/C 胶囊）不变：先复习哪张就埋其它的。别把它和牌组的 `category_order`（会话内显示顺序）混为一谈
- 复习顶栏：混合会话显示总数 + 各类别；单类别会话（C/L 胶囊）只显示该类别的符号和它的三个数，不显示整个牌组总数和另一类别（#1874）。`count_due_deduped(leaf_pairs, new_ids)` 先限额后去重——超出新卡上限、今天不出现的新卡不能挤掉同词的到期卡（#1867）。选卡只访问有到期卡的叶子，预设/新卡数批量取
- 首页父牌组的总数与混合复习顶栏用同一套算法（`count_due_any_cat`：同词去重、先限额；根 All 排除停用语言，另给每种语言的 `lang_counts`）。首页走 `count_due_any_cat_bulk`，`database/cards.py` 的 `_DueBatch` 把卡片、预设、当天新卡数等一次读出、给所有父牌组共用（不能对每个父牌组各查一遍库）。改计数规则只改这一处 (#1907)
- 测试 `tests/test_sibling_priority.py`

## 每日 50 张卡自动补充（#1281）

设置页的 **Daily card target** 开关默认开启；仅针对中文，按现有 Anki 学习日边界计算。当天到期且可学习的不同卡片与当天已经作答的不同卡片合计不足 50 时，从 Leech、★ List 交替补入，两个列表内部按 SUBTLEX-CH 整词词频排名升序（未收录排末尾）；一方耗尽后继续使用另一方。重复作答只算一张卡。为遵守同词卡片的埋藏规则，每天每词最多自动补一张，且跳过当天已经安排或作答的词；候选不足时只补现有可用的卡。

`database/daily_target.py` 在 SQLite 事务内计算缺额、选卡、重置并记录当天补卡 ID 和下次来源，防止并发请求或刷新重复补入。自动补入的卡移入当天 Daily 分类子牌组，完全重置为 `new`，不改同词其他卡、不删除作答历史。**#1412 起补入的卡不再豁免 `new_per_day`**：补充只在叶子牌组（含 #1372 类别绑定）和根牌组 All 的类别上限内补卡，已补入的卡同样受上限约束（例如把 Listening 调成 0，当天已补的 Listening 立即消失，缺口由其它类别补）；另外仍遵守删除、埋藏、暂停、未来牌组和类别开关；关闭自动补充不撤回已经补入的卡，也不修改 preset。补充入口覆盖牌组列表、直接复习以及故事生成（包括早晨 cron），发生补卡时清空内存队列。

Leech 中文列表默认按词频排列并显示排名，同时保留其他排序。每行 **Set as New Card** 完全重置该词当前标记为 Leech 的卡，保留原牌组与健康卡；原 **Unleech** 继续只解除 Leech 并恢复原进度。`POST /api/cards/bulk-leech-new` 接收 `{word_ids:[...]}`；`GET/PUT /api/daily-target` 返回 `{enabled:bool,target:int}`。

**按语言设置（#1386）**：每日补充对每种语言各自独立，`GET /api/daily-target?lang=`、PUT body 可带 `lang`（默认 `zh`，非法值 400）。中文设置键保持不变（`daily_target_enabled` / `daily_target_batch` / `daily_target_next_source` / `daily_target_count`），其它语言加后缀 `_<lang>`；西班牙语默认**关闭**，中文默认开启。目标数量可在设置页按语言修改（整数 1–500，默认 50，键 `daily_target_count[_<lang>]`；PUT 可带 `enabled` 和/或 `target`，先全部校验再写入）；调低不会撤回已补入的卡。西语排名取 `resources/es-lexicon.json.gz` 的原形频率排名（形态卡 `tener · Indefinido` 用 ` · ` 前的原形，自反动词 `quejarse` 找不到时去掉 `se` 再查）；补入的西语卡落在 `Español::<日期> · <类别>`（牌组 `lang='es'`，预设用 `_ensure_lang_preset`）。**类别配比（#1390）**：设置项 `creating_pct`（0–100，键 `daily_target_creating_pct[_<lang>]`，空串 = 不配比）决定补入的卡里 creating 占多少，其余给 listening/reading。西语默认 50，中文默认不配比（原行为）。每次选卡挑当前偏差最大的一组。改配比后，当天**还没作答的**补入卡会与它在 Saved 里挂起的同词兄弟卡互换（换下的卡回 Saved 挂起），所以当天就生效；Leech 来的卡没有 Saved 兄弟，不换。**互换只换进还有新卡余量的类别，配比只数可见（未被上限隐藏）或当天已作答的补入卡（#1414）**：否则 Listening 绑定 Neue/Tag = 0 时，Creating 卡被换成看不见的 Listening 卡，每次保存设置都再换掉几张（生产 2026-11-02 只剩 3 张 Creating）。某类别没有余量或被关闭时只跳过该类别，不排除整个词，缺口由其它类别补满（#1416；原来会把同词另一类别的卡也排除，生产上补充一张都加不进来）。`ensure_daily_targets(lang)` 是各路由的统一入口（`lang` 为 None/multi 时遍历全部语言）；`daily_target_card_ids()` 返回所有语言当天补入卡的并集。**性能（#1753）**：每次取下一张卡都会跑一次补充，所以它只读需要的卡（`_fill_rows`：今天结束前到期且未挂起的卡、leech、Saved 里的卡、当天补入的卡），不再把整个语言的卡全读进 Python；判断逻辑不变，SQL 条件只是它的超集。今天新学的卡数从当天的 `review_log` 出发查（走 `reviewed_at` 索引）。
