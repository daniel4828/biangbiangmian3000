# API 接口

> 从 `CLAUDE.md` 原文搬来（#1739）。改这一块之前先读完本文件；改完的架构决策写回这里。

## API 接口

```
# 牌组 & 预设
GET    /api/decks                                    → 带到期数量的牌组树（?lang= 过滤）
POST   /api/decks ；PUT/DELETE /api/decks/{id}       → 创建 / 重命名 / 软删除（进垃圾桶）
GET/PUT /api/decks/{id}/preset                       → 预设（yùshè - preset）设置
GET/POST /api/presets ；DELETE /api/presets/{id}
GET    /api/langs                                    → 当前使用的语言列表
GET    /api/mode                                     → {offline, local, hard_offline}（#612/#625；offline 是实时值，本地模式下每 60 秒轮询）
GET    /api/tasks                                    → 当前正在跑的后台任务（#821）：{tasks[{id,kind,icon,label,detail,percent,started_at}], count}

# 一键同步（#625，只在 LOCAL_MODE/OFFLINE_MODE 下注册；服务器上返回 404）
POST   /api/sync/start[?mode=sync|pull]              → 后台跑 sync_offline.sh，立即返回；重复提交 409
GET    /api/sync/progress                            → {running, lines[], ok, error, started_at, finished_at}

# 垃圾桶
GET  /api/trash ；POST /api/trash/{deck_id}/restore
DELETE /api/trash/{deck_id} ；DELETE /api/trash      → 永久删除 / 清空

# 复习（均支持可选 ?lang= 过滤/隔离队列）
GET  /api/today/{deck_id}/{category}                 → {card, counts}
GET  /api/today-mixed/{deck_id}                      → 混合复习模式
GET  /api/today-unfinished ；/api/today-unfinished-decks
POST /api/review                                     → {card_id, rating, user_response?} → {next_card, counts}
POST /api/review/undo ；POST /api/review/requeue
POST /api/cards/{card_id}/bury | unbury | leech
POST /api/review/due-notify-check[?force=true]       → 复习收尾提醒检查（#701）；条件不满足时不发信也不算失败，返回判定明细

# 暂停
POST /api/decks/{id}/creating/toggle-suspension
POST /api/decks/{id}/categories/{cat}/toggle-suspension
POST /api/decks/{id}/toggle-all-suspension

# 故事 & 语音（均支持可选 ?lang=）
GET  /api/story/{deck_id}/{category}                 → 今日活跃故事（如无则生成）
POST /api/story/{deck_id}/{category}/regenerate ；GET .../history ；GET .../count
POST /api/story/{deck_id}/{category}/cancel          → 中止正在跑的生成（#828）；没有在跑返回 {cancelled:false}（不假装取消过）
GET  /api/tts-file ；POST /api/preload-session/{deck_id}/{category}
GET  /api/tts-progress/{deck_id}/{category} ；GET /api/story-progress/{deck_id}/{category}
POST /api/story-sentence/{id}/star                   → 给句子加星/取消，body {starred: bool}（#692）；句子不存在 404
GET  /api/stories[?lang=&limit=]                     → 所有生成过的故事，倒序（#1023）；不含句子；排除 category='again'
GET  /api/stories/{id}                               → 单篇故事 + 全部句子；不存在 404
GET  /api/sessions[?lang=&limit=]                    → 学习会话（#1023）：从 review_log 按 30 分钟停顿切分，不建表
GET  /api/starred-sentences[?lang=&limit=]           → 全部加星句子，附生成模式/模型/episode_id/牌组/来源 + story_id/has_prompt（#692、#697）
GET  /api/story-prompt/{story_id}                    → 生成该故事的完整提示词（#697）；故事不存在 404
                                                       **不能**写成 /api/story/{id}/prompt——GET /api/story/{deck_id}/{category} 注册在前会把它当 category='prompt' 吃掉

# 知识库（播客爬虫 #479 泛化，#650–#655；详见「知识库」节）
POST /api/knowledge/add                               → body {url, china_critical?}（#731，默认 false）→ 新素材 {episode_id}；已存在 {status:"already_exists", episode_id}；不转录不摘要，前端拿 id 后另调 .../process
POST /api/knowledge/add-text                          → body {text, title?, author?, source_url?, china_critical?}（#668；#833 起除 text 外全可选，留空由 AI 从正文抽取）→ 同上契约
POST /api/knowledge/add-file                          → multipart：file（.txt/.md/.pdf/.docx，≤10 MB）+ title?/author?/source_url?/china_critical?（#835）→ 同上契约；未知类型 / 抽不出文字 / 正文太短均 400
GET    /api/knowledge/{episode_id}/chat               → 该素材的对话（#945）：{model, messages[{id,role,content,model,created_at}]}；没聊过是空数组不是 404；素材不存在 404
POST   /api/knowledge/{episode_id}/chat               → body {message, model?} → 追加一轮，返回刚存的两条消息；AI 失败 500 且**库里什么都不写**（半截对话比报错更糟）；没转录也没摘要 400；AI 关闭 400
DELETE /api/knowledge/{episode_id}/chat               → 清空该素材的对话；没有对话返回 404（不假装成功）
GET  /api/translate-selftest[?lang=zh&text=]          → 翻译通道自检（#1142）：逐条通道各问一次，返回 {working:[通道名], results:[{transport,ok,ms,result|error,cooldown_seconds?}]}
                                                       翻译全线静音时开这个页面——拦截页标题就在 error 里；lang 非法 → 400
POST /api/new-words                                   → body {text, lang?='zh', mode?='new'|'all'} → {words:[{word,pinyin,definition_de,hsk}]}（#1006）
                                                       只调 `annotate.annotate_summary()`（mode='new'，只调用方：复习听力提示滑块的中间档、与阅读模式同一个判定）不写第二套生词判定；空文本返回空表不算错误
                                                       mode='all'（#1018）→ `annotate.all_words()`：不按"是否生词"过滤，返回文本里**全部**切分出来的词（含已认识的），零 AI，翻译走 `translator.translate_batch()`
                                                       调用方：`static/app.js` 的 `_makeWordsTappable()`——Cmd/左滑显示全部释义（#996）第二遍渲染，用它给生词表以外的词也套上（不可点击的）释义 span；生词仍走第一遍，保留 ★List/✓Known 点词面板
GET/POST /api/known-words ；DELETE /api/known-words/{word} → 已认识词库（#710）：标记后 zh_annotate 不再当生词；不建卡不排程；DELETE 词不在表里返回 404（不假装成功）
POST /api/podcast/check                              → 跑一轮抓取，返回汇总 {new, summarized, emailed, failed}
GET  /api/podcast/episodes                            → 统一素材列表（不含转录全文；手动处理中的单集 status 显示为 processing）
                                                       #936 起：?sort=processed_at|published_at|created_at|title|author|duration & ?order=asc|desc（白名单，未知值回落默认而不是 400）
                                                       筛选轴 ?kind= ?platform= ?author= ?tag= ?status= 均**可重复**（轴内 OR、轴间 AND）；?since=YYYY-MM-DD、?feed_id=、?list_id=
                                                       ?include_archived=（默认 false，归档素材默认不出现）
GET/POST /api/knowledge/lists ；PUT/DELETE /api/knowledge/lists/{id}      → 列表管理（#940）；内置 Read Later 可改名不可删（删返回 400）；重名 409；不存在 404
POST /api/knowledge/lists/{id}/items ；DELETE .../items/{episode_id}      → 加入/移出列表；加入幂等；移出不在其中的返回 404（不假装成功）
POST /api/podcast/episodes/{id}/archive[?archived=false]                  → 归档/取消归档（#940）；归档素材默认列表视图不显示
GET  /api/knowledge/search?q=&limit=                   → 全文搜索（#939）：转录 + 两份摘要 + 各语言 rendition + 标题/作者
                                                       一条素材一行结果，带 fields[] 与 snippet（命中用 \x02/\x03 哨兵包住）；q 为空 → 400
POST /api/knowledge/reindex                           → 全量重建索引（正常不需要，写路径自己维护；索引与源漂移时的唯一修法）
GET  /api/knowledge/facets                            → 筛选栏所有下拉的选项，一次拿全（#936）：{kinds,platforms,authors,statuses,feeds,tags,lists,archived_count}
POST /api/podcast/episodes/{id}/retag                 → 重跑 AI 标签（#938，同步）；只替换 source='ai' 的行，手打标签不动；无摘要 → 400；不存在 → 404
GET/PUT/DELETE /api/knowledge/tags[/{id}]             → 标签管理（#938）：PUT 改名，**改成已存在的名字即合并**；名字为空 → 400；不存在 → 404
GET  /api/podcast/episodes/{id}                       → 详情（摘要 + 转录 + HSK 生词）
PATCH /api/podcast/episodes/{id}                      → 手改元数据（#937）：body 可含 title/title_en/author/platform/published_at/youtube_url/tags
                                                       只带改动的字段；空串=清空，缺席=不动；未知字段忽略；published_at 非 YYYY-MM-DD → 400；不存在 → 404
                                                       写进去的列记入 manual_fields，此后所有 AI 路径不得覆盖；tags 存 source='user'
POST /api/podcast/episodes/{id}/retry                 → 同步重跑单集（error/no_transcript/pending；#491/#500）
POST /api/podcast/episodes/{id}/process               → 手动触发单集转录+摘要（后台线程，立即返回；重复提交 409；#502）
POST /api/podcast/episodes/{id}/notify                → 按需重发通知，body {channel: signal|email}（同步；仅 summarized；重发不更新 email_sent_at；返回 {sent}，失败时 sent:false 带 detail；#530）
GET  /api/podcast/episodes/{id}/fulltext[?lang=zh]    → 已缓存的全文阅读版 {status:"ready", text, new_words}；没有则 {status:"absent"}（#972）
                                                       **永不生成** —— 打开详情页不该悄悄跑一次几万字的翻译
POST /api/podcast/episodes/{id}/fulltext[?lang=zh]    → 生成全文阅读版（同步，谷歌翻译无 AI 花费）；失败 502 带原因且**不写库**
POST /api/podcast/episodes/{id}/regenerate-summary    → 仅重跑摘要步骤（后台线程，复用已存转录，不重发通知；仅 summarized 且有转录；失败不动旧摘要/状态；#567）
GET/POST /api/podcast/feeds ；PUT/DELETE /api/podcast/feeds/{id} → RSS 源管理（#502；POST 抓取验证并提取节目标题；PUT 改 auto_process/title）
GET/PUT /api/podcast/config                           → 读/改设置（email_to/detail_level/enabled/transcriber/whisper_max_minutes/summarizer[auto|api]（#510）；feeds 已迁到 podcast_feeds 表（#502），whisper_fallback、channel_url、channel_id、whisper_title_filter 已废弃但兼容，#497）

# 提示词版本库（#581 单份自定义 → #610 每模式多个命名版本；story/qa/expository/podcast，仅中文）
# prompt_presets 表：每 mode 可存多个命名版本，最多一行 is_active=1；无生效版本 = ai.DEFAULT_PROMPT_TEMPLATES 内置默认
GET    /api/prompt-template/{mode}                   → {template, default, is_custom, variables, presets[], active_id}
DELETE /api/prompt-template/{mode}                   → 取消生效（回内置默认；#610 起不再删除已保存版本）
POST   /api/prompt-presets/{mode}                    → 新建命名版本并设为生效（body {name, template}，须含 {words}；重名 409）
PUT    /api/prompt-presets/{id}                      → 改名/改内容（body {name?, template?}）
POST   /api/prompt-presets/{id}/activate             → 设为该 mode 唯一生效版本
DELETE /api/prompt-presets/{id}                      → 删除该版本
# 旧的 PUT /api/prompt-template/{mode} 已由 POST/PUT /api/prompt-presets/* 取代（#610）

# 成本
GET  /api/costs                                      → 成本历史（动作分组；balances 列出各提供商余额，#580；Again 单句重生成有正式标签且相邻同标签 30 分钟内合并，#578）
GET  /api/costs/call/{id}                            → {prompt, response}（完整提示词含 [system] 段 + AI 回答，各截断 3 万字符，#579）

# 其他
POST /api/import                                     → 触发 YAML 导入
GET  /add[?word=生态&day=today|tomorrow|list&lang=zh|fr] → 独立加词页（#668，可收藏/存主屏；不加载 app.js）；带 word 参数时打开即自动提交（#686，供 iOS 快捷指令用），提交后从地址栏抹掉该参数以免刷新重复扣费；lang（#726）每种语言一个快捷指令
GET  /save                                           → 独立素材收藏页（#681，🔗 Link / 📋 Text / 📎 File 三个标签，#835；同样不加载 app.js）

# 书籍阅读器（#836，详见「书籍阅读器」节）
GET    /api/books                                    → 书列表（每本带 progress = {语言: 页码}）
POST   /api/books                                    → 上传 EPUB/PDF（multipart：file + 可选 title/source_lang/char_budget）
                                                       → {job_id}；解析+切页在后台线程，抽不出正文时任务失败且不入库
GET    /api/books/upload-progress/{job_id}           → 轮询上传解析结果；未知 job → 404
DELETE /api/books/{id}                               → 删书（级联删页/rendition/进度 + 磁盘原件）；不存在 → 404
GET    /api/books/{id}/page/{page_no}[?lang=zh]      → 该页译文+生词 {text, new_words, ref_label, page_count, cached}
                                                       未缓存时同步翻译+标注（几秒）；翻译失败 → 502 且**不写库**；越界 → 404
POST   /api/books/{id}/progress                      → body {lang, page_no}；进度按 (书, 语言) 各存一份

# 信箱（#960，详见「信箱」节）
GET    /api/mailbox[?offset=&limit=&q=&range=week|month|all] → 收件箱一页（倒序），只取信封；不下载正文、不改任何标志位
                                                       range 默认 week（日历周，周一起，#968）；非法值回落默认而不是 400
                                                       屏蔽发件人的邮件不返回，返回 hidden 计数说明少了几封
DELETE /api/mailbox/{uid}[?uidvalidity=]             → 移到 [Gmail]/Trash（#968），30 天内可恢复；不做 expunge
POST   /api/mailbox/{uid}/process[?uidvalidity=]     → 取这封（BODY.PEEK）→ 入库 → 摘要交给播客那条 process
                                                       正文无法成文 → 400 带原因（不建空条目）；UID 过期 → 502 让前端刷新
                                                       已存在 → {status:"already_exists", episode_id}，不二次付费
GET    /api/mailbox/senders[?refresh=1&range=]       → 按发件人聚合（封数按 range 统计，缓存按 range 分开）（扫描结果 ∪ 已订阅），已订阅优先、再按封数倒序（#965）
                                                       缓存 5 分钟，refresh=1 绕过；IMAP 不可达时仍返回已订阅的发件人（退订不能依赖邮箱在线）
PUT    /api/mailbox/senders                          → 订阅/退订，body {address, auto, name?}（订阅会自动解除屏蔽）
PUT    /api/mailbox/senders/block                    → 屏蔽/解除，body {address, blocked, name?}（屏蔽会清掉自动开关，#968）
DELETE /api/mailbox/senders/{address}                → 忘掉该发件人的设置（回到手动、不屏蔽）；**不删任何邮件**；无该行 → 404

# AI 词典（#746，详见「AI 词典页」节）
GET    /dict[?q=anordnen]                            → 独立词典页（不加载 app.js）；带 q 时打开即查询并抹掉参数
POST   /api/dict/lookup                              → body {query, lang?='zh', model?, replace_id?} → {id, created_at, query, result}
                                                       同步约 5–15 秒；query 空 / lang 非 zh / AI 关闭 → 400；解析失败 → 500 且**不写库**
                                                       replace_id（#777，Repeat 按钮）→ 覆盖该行而非新增；行不存在 → 404；失败时旧答案不动
POST   /api/dict/lookup-stream                       → 同上 body，流式（#1381）：text/event-stream，事件 {type:"delta",text} … 最后 {type:"done",record}（record 同 /lookup 返回）或 {type:"error",detail}
                                                       开流前的校验失败（空 query / 非法 lang / AI 关闭 / replace_id 不存在）仍是普通 HTTP 400/404；流内失败只发 error 事件且**不写库**
GET    /api/dict/history[?q=&limit=]                 → 历史列表（不含 result_json；q 对 query/headline 做 LIKE）
GET    /api/dict/history/{id} ；DELETE /api/dict/history/{id}  → 单条 / 删除；不存在均 404（不假装成功）
POST   /api/dict/chat                                → 无状态词典聊天（#1510）：body {messages:[{role,content}], lang, model?}（只保留最后 20 条，最后一条必须是非空 user，否则 400）
                                                       → {reply, entry|null, add[], model, id|null, history_text}；entry 非空时按 /lookup 同样入 dict_queries；解析失败 500 且不写库
GET    /api/quick-chats[?limit=] ；GET /api/quick-chats/{id}  → 快捷窗口聊天历史（#1584）：列表（无 turns，带 turn_count）/ 单个完整对话；不存在 404
PUT    /api/quick-chats                              → body {id?, lang, title?, turns[]}：整段对话 upsert，返回 {id, updated_at}；turns 空 / lang 非 zh|fr|es → 400；id 不存在 → 404；title 留空取首轮 user 前 80 字；只留最后 200 轮
DELETE /api/quick-chats/{id}                         → {ok:true}；不存在 404
GET    /quick                                        → Mac 快捷窗口页（#1510，不加载 app.js）
POST /api/words/{id}/to-day                          → 词条详情页 → Today / → Tomorrow：body {day, confirm?}；只在 ★ List → 直接提升；已在学 → 先返回 needs_confirmation，confirm=true 才重置为新卡（同 #675/#888）
POST /api/add-word-ai                                → 界面内添加生词（#627）；body {word_zh, day?:today|tomorrow|list, lang?:zh|fr}（#636、#677；#715 起界面一律传 list，接口三值仍有效；lang 见 #726，已存在的词按 entries.lang 落点、不听该参数）；新词返回 {job_id}，已有词直接返回 {status}。**全应用唯一的加词入口**（#643）：顶栏 ＋、播客生词表格、复习界面长按菜单都走它
GET  /api/add-word-ai/progress/{job_id}              → 轮询后台生成+导入的结果
POST /api/{es|fr}/irregular-form-cards                 → 给收藏里的西语不规则动词补缺的形态卡（#1296；#1539 起只建不规则时态）：{created[], skipped[], errors[], activated[]}；零 AI、幂等；无 es 词汇表 → 400
                                                       可选 body {"activate": true}（#1438）→ 同时把 Saved 里的形态卡搬进今天的 creating 牌组并同步暂停；activate 非布尔 → 400；无 body 照旧
GET    /api/es/tense-focus                           → 今日时态（#1434）：{settings, current, available}
PUT    /api/es/tense-focus                           → 部分更新 {enabled?, tenses?, days?}；校验失败 400；成功后同步形态卡暂停（#1438）
POST   /api/es/tense-focus/step                      → body {delta: 1|-1}，前进/后退一个时态；同样同步形态卡暂停
GET    /api/{es|fr}/verb-slot-weights                  → 西语动词槽位权重（#1306）：{weights, defaults, labels{tenses,persons}}
PUT    /api/{es|fr}/verb-slot-weights                  → body {tenses:{code:w}, persons:{code:w}}；未知代码/负数/非数字/整组全 0 → 400；返回同 GET
DELETE /api/{es|fr}/verb-slot-weights                  → 恢复默认权重；返回同 GET
GET  /api/browse                                     → {deck_id?, category?, state?, q?, lang?}
GET  /api/browse-words[?lang=] ；GET /api/search-words?q=[&lang=]  → Browse 页的词表/搜索（#815）：按 **entries.lang** 过滤（不是 decks.lang——无卡片的 reference 词条也要出现），不传则返回全部；前端还按语言过滤侧栏牌组树、非中文时隐藏 Hanzi 区
DELETE /api/word/{id}                                → Browse 单行 🗑：硬删除词条及其全部卡片（级联，不进垃圾桶）；不存在返回 404（不假装成功）
GET  /api/stats ；/api/retention ；/api/card-evolution（均支持 ?lang=）
```

---
