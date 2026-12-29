# AI 词典页与 Mac 快捷窗口

> 从 `CLAUDE.md` 原文搬来（#1739）。改这一块之前先读完本文件；改完的架构决策写回这里。

## AI 词典页 `/dict`（#746）

Daniel 长期把 DeepSeek 聊天当中文词典用，再手工把结果复制进加词框。这个页面把词典搬进应用：输入德语/英语/中文的词、词组或句子 → AI 返回**结构化**查词结果 → 每个候选译法旁边一个 `★` 按钮直接加进 ★ List。**单轮问答，不做追问**（Daniel 明确说他从不追问，查完直接输下一个）。

- **结构化 JSON 而非自由 Markdown**：这是整个功能成立的前提——只有结构化才能让选项变成可点的按钮。契约见 `ai.DICTIONARY_PROMPT` 里嵌的示例（`headline`/`kind`/`sentence`/`groups[].options[]`）
- **提示词移植自 `de-zh-bot` 技能**（`ai.DICTIONARY_PROMPT`）：中文输入**直接给全部义项、不给选择**；德/英输入一律先分析 + `a/b/c` 选项（**不用数字**）+ 明确推荐、**倾向口语**（Daniel 反复强调的偏好）；整句先整句翻译再逐词拆解，每个成分单独可加词；解释语言德语，单词可附法语
- **语言问题（kind `question`，#1896）**：输入是在问语言本身（「ocultar 和 esconder 有什么区别」「wann benutzt man …?」）时，不翻译问句，而是先用德语直接回答（`answer`，2–5 句纯文本）；涉及的词各成一组、可单独加词，问题本身永远不可加词、没有整句卡片。普通的问句（「Wann hast du nächste Woche Zeit?」）仍是待翻译的句子，「was heißt X」仍按查 X 处理。不多发 AI 调用（`ensure_components` 不处理它）。`answer` 紧跟在 `kind` 后面，流式输出时最先出现。多轮聊天照旧在 `reply` 里回答，不用这个 kind
- **加词仍走 `/api/add-word-ai`**（`shared.js` 的 `addWordViaAi()`）：`★` 之后照常花 30 秒生成完整词条（例句/汉字分解/量词/同义反义词齐全）。词典**不得**成为第二条加词管线（#643），哪怕它手里已经有译文——省下的那一次调用换来的是内容简陋、与其它词条不一致的条目
- **解析失败不写库**：`ai.dictionary_lookup()` 解析不出 JSON 或缺 `groups`/`zh` 就抛 `ValueError` → 500 带原始回复前 500 字。空壳词典条目比报错更糟
- **流式输出（#1381）**：模型要写 300–500 token 的 JSON，原来整段写完前端才渲染，等 4–14 秒。现在 `/dict` 页和顶栏搜索弹窗走 `POST /api/dict/lookup-stream`（`ai._stream_api` 逐段 yield，记账与 `_call_api` 一致）。必须是 `text/event-stream`：GZip 中间件和 Caddy 对这个类型不缓冲，别改成别的 media type。事件 `delta` → `done`（带已存库的 record）或 `error`；**全文收齐后才 `ai.parse_dictionary_response()` 校验并存库**，校验失败只发 `error`、什么都不写（Repeat 的旧答案原样保留）。前端 `shared.js` 的 `parsePartialJson()` 容错解析半截 JSON，`dictLookupStream()` 每帧最多回调一次 `onPartial`；渲染用 `renderDictResult(..., {pending:true})`，此时**不显示 ★ 和 ↻ Repeat**——半截的 `zh` 绝不能被加进词表。`/api/dict/lookup` 非流式端点保留
- **Codex 快速档（#1852）**：走 Codex 订阅时，词典三种 purpose（`dictionary`/`dictionary_chat`/`dictionary_components`）请求 Codex 快速档（exec `-c service_tier="fast"`，app-server `turn/start` `serviceTier:"priority"`），并用模型最低推理强度（`ai._gpt_reasoning_effort(model, False)`，gpt-6-luna = none）。快速档消耗更多订阅额度；Codex 拒绝时照旧回退付费 API
- **Codex 隔离线程（#1856）**：词典 purpose 走 app-server 隔离线程：`thread/start` 带 `baseInstructions`/`developerInstructions` + `isolatedDynamicTools:true` + `environments:[]`（实验接口，`initialize` 带 `capabilities.experimentalApi`；隔离变体不能带 `cwd`），去掉 Codex 默认每次附带的约 40 KB 代理提示和工具定义（实测 40 KB → 2 KB）。codex 拒绝隔离（JSON-RPC 错误，请求 id 20）时，同一进程退回普通 `thread/start`（id 2）。非流式词典调用（含 ensure_components）也改走 app-server 收集 delta（`ai._call_codex`），因为 exec 没有隔离
- **后台常备预热好的 Codex 进程（#1882）**：`thread/start` 才触发 Codex 建 WebSocket + 预热，所以每次现开进程的等待都落在用户身上；现在 `codex_sub` 常备一个已 `initialize`、隔离线程已 start 的备用 app-server，词典请求直接 `turn/start`，用完后台再补一个；只在词典使用或输入框获得焦点（`POST /api/dict/warm`，前端节流 60 秒）后保温 60 分钟，每 240 秒换新；备用失效就照旧现开。另：非快速 turn 显式发 `serviceTier: null`，因为 app-server 会读服务器用户的 `~/.codex/config.toml`，那里的 `service_tier="fast"` 不能让做卡片等用途也变快速档
- **↻ Repeat 按钮（#777）**：结果标题行右侧，用**同样的 query 原样再问一次**（AI 有随机性，多半会换个说法）。`POST /api/dict/lookup` 的可选 `replace_id` 让这次结果 **UPDATE 覆盖那一行**而不是新增 —— 重查的语义是"刚才那个答案不好"，不是"两个都留着"。三条规矩：① `replace_id` 指向不存在的行 → 404，绝不静默降级成新增；② 解析失败（`ValueError`）时什么都不写，**旧的好答案原样保留** —— 一次失败的重试不能毁掉它本想改进的东西；③ 覆盖时 `query`/`lang` 不动，只换答案，`created_at` 刷新（历史仍按"最后回答时间"排序）。从历史里点开的旧记录同样能 Repeat
- **`dict_queries.headline` 是反范式的一列**：历史列表不该为了显示一行标题去解析 50 份 `result_json`
- **`lang` 目前只支持 `zh`**，传别的值返回 400——拿中文提示词去答法语请求会静默生成一个**看起来合理但错误**的词条（同 #726 在加词侧的教训）
- **页面不加载 `app.js`**（同 `/add` #668、`/save` #681）；`?q=` 打开即查询，随后 `history.replaceState` 抹掉参数——否则刷新或 iOS 恢复标签页会静默再花一次 AI 钱（#686 踩过）
- AI 返回的文本一律 `textContent`/`createElement` 渲染，全页无 `innerHTML` 拼接
- **紧凑模式 `popup=1`（#1955）**：Android 选词小窗口用。没有标题、按钮和历史（也不请求历史）；查询词可走片段 `#q=…`（不进访问日志），有查询词时不弹键盘、查完不清空；含汉字按 `zh`，否则用上次在小窗口里选的语言（`localStorage.dictPopupLang`），点语言按钮立即重查（只有最新一次查询能改界面）；「已在词库」确认铺满整个窗口。超过 500 字符不发请求（所有模式）

---

## Mac 快捷窗口与词典聊天（#1510）

- `mac/` 里是原生 Mac 应用（用 `mac/install.sh` 构建安装）：全局快捷键弹出浮动面板，面板里是 WKWebView，加载服务器的 `/quick`；该应用不含任何词典逻辑
- 🔴 **改完 Mac 应用（`mac/` 或 `static/quick.html`）就直接重启它**，不等 Daniel 说（2026-11-14 他明确要求）：改了 `mac/` → 合并后跑 `bash mac/install.sh`（构建+退出旧版+启动）；只改了 `quick.html` → 等部署上线后 `pkill -x biangbiang-quick; open "/Applications/Biangbiang.app"`（页面只在启动时加载）。两者都要在沙箱外执行
- 面板位置（#1528/#1532）：下边缘默认在屏幕高度 1/8（12.5%）处，向上生长，最高到距顶部 12.5%；新问题锚定在消息区顶部，回答从头可读；页面逐个测固定部分上报自然高度（#1526）
- **位置和大小由 Daniel 在菜单「Wörterbuch-Fenster…」里自己改（#1534）**：`PanelSettings`（`QuickPanel.swift`）读 `UserDefaults` 的 `panelBottomPercent`/`panelTopPercent`/`panelWidth`/`panelMaxHeight`，空 = 默认，下次打开生效。拖动上边缘同样写 `panelWidth`/`panelMaxHeight`。**他要换数值时提醒他用这个菜单，不必改代码**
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

---

## Ask 标签（#1763）

> **#1834 起部分撤回**：手机上**恢复了可收起的悬浮查词框**（› 收起、右侧把手、`localStorage.searchComposerHidden`，所有宽度），底部标签栏回到 5 个、没有 Ask 标签——Daniel 用了一天觉得小查词框更快。Ask 聊天视图和历史保留，从「More」/侧边菜单的「💬 Ask」进入。下面是 #1763 当时的说明，涉及「没有悬浮框」「第 6 个标签」「不能再隐藏」的部分已作废。

> **#1869**：打开的查词框落到屏幕最底部，以悬浮卡片浮在底部标签栏**前面**，标签淡出且不可点（标签栏背景保留）。因为它盖住了导航，手机/平板（< 1000px）上每次加载、每次切换视图都默认收起（`foldSearchComposer()`），只有桌面还记忆 `localStorage.searchComposerHidden`。打开/关闭是从右侧把手「长出来/缩回去」的动画（`home.js` 的 `_composerMorph`，系统设了减少动态效果时直接切换）。词典弹窗打开时 header 的 z-index 902 不变。手机复习界面同理（#1875）：打开的框盖在底栏（Check/Show Answer、评分）和 Undo 前面，这些按钮淡出且不可点，把手仍在 Undo 上方。

- 手机/平板（< 1000px）**没有悬浮搜索框了**：底部标签栏第 6 个标签「Ask」打开全屏词典聊天（`view-ask`，逻辑在 `static/js/ask.js`，照搬 `quick.html` 的发送/流式/建议/加词逻辑，界面标签英文）
- **每次点 Ask 都开一个新聊天**（`openAsk()`）；只有浏览器「返回」（`openAsk({keep:true})`，例如从建议行点进词条再返回）保留当前聊天。回复还在生成时点新聊天不会阻塞：那一轮写进它自己的聊天对象并保存，不会渲染到新聊天里
- 聊天历史走 `/api/quick-chats`，**与 Mac 快捷窗口共用同一张 `quick_chats` 表**；顶栏「History」列出过往聊天（点开恢复、✕ 删除），「New」新开一个。语言存 `localStorage.askLang`，默认 `_headerSearchLang()`
- 桌面（≥ 1000px）保留悬浮搜索框，**不能再隐藏**（`#hs-collapse`、`#hs-edge-tab`、`body.hs-hidden`、`localStorage.searchComposerHidden` 全部删除）；侧边菜单多一项「💬 Ask」打开同一个视图。Ask 视图内悬浮框在所有宽度都隐藏
- 手机上 `#view-ask` 是 `position: fixed`，底边 = `--nav-total`（标签栏）或键盘打开时的 `--kb-offset`；手机上该视图隐藏顶栏
- `_hsLayout()` 在悬浮框不可见（高度 0）时不再更新 `--search-bar-h`
- 测试见 `tests/test_ask_tab.py`（只做源码文本检查，界面行为需手机上手测）

---

## Mac 翻译窗口与 OCR（#1933）

- 快捷键：⌥⇧D 划词翻译；⌥⇧S 截图 OCR 翻译（译文自动复制）；⌥⇧O 仅 OCR（识别出的文字直接进剪贴板，不开页面）。原生部分在 `mac/`
- 页面 `/translate`（`static/translate.html` + 纯函数 `static/translate-core.js`，不加载 `app.js`）
- 原生 → 页面：`window.translateStart({text, target, second, copy})`。`copy` 为 true 时只有这一次的译文自动复制；`text` 为空 = 清空并聚焦原文框
- 页面 → 原生：`window.webkit.messageHandlers.translate`，**带回复**（`postMessage` 返回 Promise）：`{type:'translate', text, source, target}` → `{text, detected}` 或 reject（中文代码传 `zh-CN`，source 可为 `auto`）；`{type:'copy', text}` → true；`{type:'close'}`
- 页面支持的语言：de en zh es fr it pt nl pl ru tr ar；原生设置里只能提供这些
- **翻译顺序（#1991）**：macOS 离线翻译（`LocalTranslate.swift`，macOS 26+，语言已下载）→ Google（返回 429/403 后停 15 分钟）→ 服务器。2026-12-28 Google 对应用的请求也全部返回 429。服务器后备用 purpose `translate_window`（Codex 快速模式，约 1 秒；`translate_fallback` 约 3 秒），按快捷键时先调 `/api/dict/warm`
- **文字识别预热（#1991）**：每次重新安装后 macOS 要重新编译 Vision 模型，小图和大图各约 27 秒，之后识别只要 0.03–0.3 秒。所以 `ScreenOCR.prewarm()` 在启动时和按快捷键时各跑一次小图和大图
- **拼音（#1991）**：含汉字且不含假名的文字下面显示拼音，来自 `POST /api/pinyin`（`zh_annotate.pinyin_text`，按词分写）
- **为什么由 Mac 直接请求 Google**：Google 封机房 IP（#1140），服务器的 `/api/translate` 只在原生请求失败或没有原生时作后备
- **第二语言规则**：原文已经是目标语言时改译成 `second`（默认 zh）；默认目标不变，下一段文本仍从默认目标开始
- 长文本按换行切成 ≤4000 字符的块依次翻译，总上限 20000 字符
- 框的语言是正在学的语言（`/api/langs`，设置里关掉的不算）时，框下直接有「Heute / Morgen」按钮，加整段文字（≤200 字符，#1961）
- 译文到达之前或翻译失败时，原文框下已经显示这些按钮（#1999）：语言由 `candidateLangs` 猜；有多个可能时先选 ES / FR；译文到达时这一行保留同样的日期按钮，点击不会丢
- 选中文字弹出「Heute / Morgen」气泡，加词**仍只走 `addWordViaAi()`**（`/api/add-word-ai`，#643）；不是学习语言的词不能加
- 测试：`tests/test_translate.py`、`tests/translate_core.test.cjs`
- 翻译窗口失去焦点就隐藏，同词典窗口（#1936）；菜单「Übersetzer öffnen」重新显示上次的内容；WebView 从启动起一直保留（#1991）
- 划词图标（#1952）：Chromium / Electron 应用常把选区报告成空字符串，所以「空」不等于没选中：鼠标指针像在文字上就显示图标，点击时才用 ⌘C 读。诊断：`log show --predicate 'category == "selection"'`（不含文字内容）
- 图标旁的 T / T+1（#2002）：点一下直接加到今天 / 明天，不开窗口，用 Toast 反馈。原生调 `window.translateAdd({text, day})`；页面发 `{type:'toast', title, detail?}`、`{type:'detect', text, langs}` → 语言代码或 null（候选语言加 de、en 一起比）、`{type:'show'}` → 窗口原先是否隐藏（「已在词库」确认框要能看见，答完再关）。语言不明或不是学习语言时 `translateAdd` 返回 false，原生改为带着文字打开翻译窗口。开关：「Übersetzung…」里的「Dort auch T und T+1 zeigen」（默认开）
- 翻译页在 Mac 应用包里（#1965）：`bundle.sh` 复制 `static/translate.html` 和它引用的 js/css，`TranslatePage` 把它们嵌进页面，以 `<服务器>/translate` 为地址加载，所以窗口不等网络。🔴 改了这些文件，要在 Mac 上重新运行 `mac/install.sh` 才生效。直接请求 Google 时不用系统代理（WPAD 不回答时会卡住所有请求）
- **Android 小窗口 `/translate?popup=1#q=…`（#1969）**：同一页面的紧凑模式。没有「Tauschen」；语言选择在各自文字上方；选中一部分文字时不弹气泡（会和 Android 自己的选词菜单重叠），而是下面的「Heute / Morgen」改为加选中的部分。语言列表在小窗口里面展开（代替译文，右上角 ✕ 关闭），不用原生 `<select>` 弹窗：Android 会把它画成几乎全屏的对话框
  - 由手机上的页面直接请求 Google（原因同上，不带 Cookie 和 referrer），失败才走 `/api/translate`
  - 原文是德语时译成 `localStorage.translatePopupSecond`（默认 zh；在窗口里选别的目标语言时记住）
  - 旧版 Android 应用（≤ 1.16）仍打开 `/dict?popup=1#q=…`，`dict.html` 把它转到这里；`view=dict` 表示真的要词典
