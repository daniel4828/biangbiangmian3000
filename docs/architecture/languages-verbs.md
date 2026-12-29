# 多语言与罗曼语动词（西语/法语）

> 从 `CLAUDE.md` 原文搬来（#1739）。改这一块之前先读完本文件；改完的架构决策写回这里。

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
- **命令式有自己的人称权重（#1605）**：`imp_aff`/`imp_neg` 没有 yo，`3s`/`3p` 是 usted/ustedes，通用权重（3s = él，47）会让 usted 占 61%。`es["verb_slots"]["imperative_person_weights"]`（tú 55 / usted 20 / nosotros 15 / ustedes 10 / vosotros 0）按通用权重在命令式人称上的总和归一化，所以命令式整体份额不变。唯一入口 `verb_slots.person_weight(pw, tense, person)`：普通轮换、形态卡、今日时态、`conj_patterns.pick_person` 都走它，别处不许再直接读 `pw[person]` 当槽位权重；设置页可改：设置页 "Persons (Imperativo)"（tú/usted/nosotros/vosotros/ustedes；法语 tu/nous/vous），存于同一个 `{lang}_verb_slot_weights` 的 `imp_persons` 键（可选，旧数据/旧请求无此键就用配置默认；`GET/PUT/DELETE /api/{lang}/verb-slot-weights` 的 `weights`/`defaults`/`labels` 都带 `imp_persons`）。可编辑值通过 `person_weight(..., imp_weights)` 参数传入（`assign_slots`、`_assign_focus`、`conj_patterns.pick_person/focus_persons/_word_pattern_keys` 都要传），不传则用配置默认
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
- **填空里的德语人称（#1976）**：Creating 卡目标词空格里的德语释义前加人称，如 `(du) sprechen`、`(er/sie/es) gehen`（中文卡、名词、不定式/分词/副动词不加）。后端 `verb_slots.form_persons()` 给出“变位形→人称代码”（命令式带 `i` 前缀，随卡片 `form_persons` 下发），前端 `verbPersonHint()` 按句子的槽位、主语代词和德语译文决定标签；测试见 `tests/verb_person_hint.test.cjs`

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
- **时态是 Conjugation 的下级标题**：只有总开关（`.info-box > .section-label`）有背景条和大写；各时态（`.conj-tense-title`）是带下划线的普通文字，展开的那个用主色。不要给时态行加背景或分隔线（Daniel 2026-12-28）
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
- **时态说明（#1485）**：同一次调用返回 `why`（1–2 句德语，点出信号词），存 `story_sentences.tense_reason`。卡背的「为什么用这个时态」按钮（时钟加问号图标，`toggleTenseNote()`）点开后在按钮栏下面显示一段简短文字（`#tense-note`），不是对话框、没有输入框、不弹键盘，上面的内容不动、下面的内容往下推；有 `tense_reason` 时**直接显示、不发请求**，旧句子没有说明时只问一次 `/api/sentence-question` 并在本卡内记住答案。原来的卡片 AI 聊天（#853/#1362）已于 #1840 删除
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

## Browse 排序按语言（#2006）

Pinyin / Hanzi 排序只给中文；其他语言显示 A→Z / Z→A（按单词本身，用该语言的 collation）。切换语言时保留升降序方向（`_syncSortOptions`）。
