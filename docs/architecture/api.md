# API 接口

> 从 `CLAUDE.md` 原文搬来（#1739）。改这一块之前先读完本文件；改完的架构决策写回这里。

## API 接口

```
# 账号（仅 MULTI_USER=1；否则全部 404）。错误：{code, detail}，AuthError.code → 400/403/404/409/429
GET/POST /login ；POST /logout                       → 表单登录 / 注销（撤销会话、清 Cookie）；登录页从 URL fragment `#u=…&p=…` 预填用户名和密码并立即清掉 fragment，不自动提交（#1858）
GET/POST /invite/{token}                             → 接受邀请（用户名、显示名、密码两次）→ 建账号和库 → 登录
GET/POST /recover/{token}                            → 找回：设新密码，撤销全部会话
GET    /api/account                                  → {multi_user:true, id, username, display_name, is_admin, is_owner}；单用户模式 200 {multi_user:false}（T42）。所有 /api/* 响应默认带 Cache-Control: no-store；POST /logout 带 Clear-Site-Data
POST   /api/account/password {current,new}           → 改密码（每账号 15 分钟 5 次；保留当前会话）
GET    /api/account/limits                           → {codex:{enabled,share_pct,allowed_pct,request:{id,status}|null}, ai:{budget_usd,spent_usd,unlimited}, tts:{limit_chars,used_chars,unlimited}}（T43、T66；用完时相关接口返回 429 {code,detail}；codex.enabled 仅对走订阅的成员为 true，owner/单用户为 false 且其余字段 null；Codex 份额用完 → 429 code "codex_quota"）
POST   /api/account/quota-request                    → {request:{id,account_id,day,status,share_at_request,grant_pct,matrix_event_id,created_at,…}}（T66）：成员「向 Daniel 要更多」；每天每账号只有一个 pending（再点返回已有的）；新建时后台通知 Matrix（matrix_bridge.send_quota_request，失败只记日志）；owner/单用户 400；订阅开关关闭（成员不走订阅）400 code `codex_quota_off`；每账号每天最多 3 个请求，第 4 个 409 code `quota_request_limit`（"Too many requests today."）
GET    /api/onboarding                               → {needed, has_cards, has_reviews[, langs, new_per_day:{lang:n}]}（T62）；needed 仅在多用户模式、非所有者、库里没有词条和复习记录且 app 设置 onboarding_done≠"1" 时为 true；所有者/单用户模式永远 needed:false
POST   /api/onboarding {langs:[...], new_per_day:5|10|20} → 启用所选语言（zh 不能关）、写默认预设和各语言预设的 new_per_day、建各语言牌组树、设 onboarding_done=1，同一个 transaction；幂等；所有者 403、单用户 404、已有词条/复习记录 409、参数错 400
GET    /api/account/sessions ；DELETE /api/account/sessions/{id} ；POST /api/account/sessions/revoke-others
# MCP 与 OAuth（#1864，仅 MULTI_USER=1，否则 404；详见 mcp.md）
GET    /.well-known/oauth-protected-resource[/mcp]   → 受保护资源元数据（resource = <base>/mcp）
GET    /.well-known/oauth-authorization-server       → 授权服务器元数据
POST   /oauth/register                               → 动态客户端注册（只接受公开客户端；重定向地址白名单）
GET/POST /oauth/authorize                            → 授权确认页 / 提交同意（PKCE S256）
POST   /oauth/token                                  → 授权码或 refresh token 换令牌（access 1 小时，refresh 180 天滑动轮换）
POST   /mcp                                          → MCP JSON-RPC；只认 OAuth access token 或固定令牌（Cookie/Basic 无效）
GET    /api/account/connections                      → {mcp_url, connections:[{id,client_name,redirect_host,created_at,last_used_at}]}
POST   /api/account/connections {name}               → {token, connections}：新建固定令牌（只用于 /mcp，明文只返回这一次，#1957）
DELETE /api/account/connections/{id}                 → 断开一个连接
# 管理员（require_admin；从不读学习内容）
GET    /api/admin/accounts ；GET /api/admin/audit[?limit=]
GET    /api/admin/quota                              → {members_use_subscription, daily_pct, grant_pct, tokens_per_percent, members:[{id,username,display_name,share_pct,allowed_pct,request}], requests:[今天的 pending 请求]}（T66）
POST   /api/admin/quota-requests/{id}/approve ；…/deny → {request}（仅 owner，非 owner 管理员 403，免得管理员给自己加份额；批准 = 当天 +MEMBER_CODEX_GRANT_PCT；幂等，已决定的原样返回；未知/过期 404；写审计 quota_approved/quota_denied）
PUT    /api/admin/settings/members-use-subscription {enabled} → {members_use_subscription}（仅 owner；控制库设置，默认开；写审计）
GET    /api/admin/usage?range=window|today|7d|30d&account=<id> → {range, since(UTC), now, plan{available,known,used_pct,resets_at,window_mins,as_of,app_pct,outside_pct,weekly}, refreshing, tokens_per_percent, members_use_subscription, defaults, builtin_defaults, accounts[{…,backend,totals,window_pct,today{…},limits}], totals, by_action, by_model, actions(最多 100), actions_total}（#1859，管理员可读；account 只过滤 totals/by_*/actions；只含数字、模型名和去掉 ":" 后内容的 purpose/动作名，从不含 prompt/response；同一 HTTP 请求里的 AI 调用算一个动作；range 错 400、账号不存在 404）
PUT    /api/admin/usage-limits/default ；PUT /api/admin/usage-limits/{account_id} {codex_pct,api_usd,tts_chars}（数字或 null；缺省 = null，整体替换）→ {limits}（#1859，仅 owner；超范围/非数字 400、账号不存在 404、对 owner 400 "The owner has no limits."；写审计 usage_limits_changed）。优先级：账号值 → 默认值 → 环境变量
# AI 接入（#1911，全部仅 owner；单用户模式同样可用；响应和日志里从不出现密钥，只有后四位）
GET    /api/admin/ai-access                          → {keys:[{id,label,console_url,configured,last4}], codex:{installed, login:{state,url,code,expires_at,detail}}}（不联网）
POST   /api/admin/ai-access/check {target:"codex"|openai|deepseek|zhipu|qwen|anthropic} → {state:"ok"|"rejected"|"missing"|"unclear", detail}（免费检查：密钥查模型列表、Codex 读限额；未知 target 400）
PUT    /api/admin/ai-access/keys/{provider} {key}    → {keys, check}（先测试再写入 .env 并立即生效；提供商 401 → 400 且什么都不改、格式不对 400、未知提供商 404、写不进去 500；写审计 ai_key_changed，detail = 提供商 id）
POST   /api/admin/ai-access/codex-login {start:true} → 登录状态（运行 `codex login --device-auth`，已在进行就返回现有的；没装 codex 400；写审计 codex_login_started）
GET    /api/admin/ai-access/codex-login ；DELETE 同路径（取消）→ 登录状态（idle|starting|waiting|success|failed|cancelled）
POST   /api/admin/invitations {note} → {invitation, link}（链接只返回一次）；GET /api/admin/invitations ；DELETE /api/admin/invitations/{id}
POST   /api/admin/accounts {username,password} → {account, link}（#1858）：管理员直接建成员账号；link 是 `<base>/login#u=…&p=…&v=1`，账号密码放在 fragment 里（浏览器不发给服务器，不进日志；`&v=1` 防止聊天软件截掉末尾标点），只返回一次；用户名重复 409、弱密码/用户名不合法 400、非管理员 403；写审计 account_created；密码不记日志
POST   /api/admin/accounts/{id}/disable|enable ；POST /api/admin/accounts/{id}/admin {is_admin}
POST   /api/admin/accounts/{id}/recovery → {link, expires_in}（对 owner 只有 owner 自己能做）
GET    /sw.js                                        → Service Worker 脚本（member；application/javascript，Cache-Control: no-cache；#1826，见 browser-cache.md）
# 公开路径：/login /logout /invite/* /recover/* manifest 与图标 /static/logo.svg /static/nozoom.js /api/health；
# 其余未登录：/api/* → 401 JSON，页面 → 303 /login。Cookie 登录的 POST/PUT/PATCH/DELETE 必须同源（Origin/Referer），否则 403 csrf
# 访问类别（T41，MULTI_USER=1）：每条路由在 `route_policy.py` 里有明确类别 public / member / owner / admin；
# `tests/test_route_authorization.py` 枚举 main.app 的全部路由，没列进表的新路由会让测试失败——加路由必须先分类。
# 单用户模式下 owner/admin 守卫全部放行。详细表与理由：docs/multi-user-release/tasks/T41.md
# Access class: admin  GET /api/logs（共享日志缓冲含所有账号的内容）、POST /api/restart
# Access class: owner  POST /api/sync/start、GET /api/sync/progress（笔记本同步）、POST /api/import、POST /api/import/directory（读服务器主机目录）
# Access class: member（部分返回仅限）GET /api/costs 的 balances 只给管理员（成员得 []）；/api/ai-backend 的 codex 状态和 "subscription" 选项只给 owner；
#               /api/kahneman/* 的共享章节文件只给 owner（其他账号 available:false）

# 牌组 & 预设
GET    /api/decks                                    → 带到期数量的牌组树（?lang= 过滤）
POST   /api/decks ；PUT/DELETE /api/decks/{id}       → 创建 / 重命名 / 软删除（进垃圾桶）
GET/PUT /api/decks/{id}/preset                       → 预设（yùshè - preset）设置
GET/POST /api/presets ；PUT/DELETE /api/presets/{id}
                                                    → #1885/#1900：GET 每项带 deck_count、bindings[{lang,category}]、lang_defaults[语言代码]；POST ?name=&clone_from_id= 完整复制（含类别覆盖，来源不存在 404）；POST 与 PUT 改名：空名 400，重名 409；DELETE ?replacement_id=：预设不存在 404；最后一个预设、仍在使用（牌组/默认/语言默认）却没给替代、替代不存在或等于自身 409；类别绑定直接删除
POST   /api/presets/apply                            → #1924：body {preset_ids:[int], fields:{…}}，只把给出的字段写进这些预设（一个事务），并清掉这些字段的类别覆盖；返回 {ok, count}；空列表/未知字段/name/非法 queue_mix 400，任一预设不存在 404（什么都不写）
GET    /api/new-limits?deck_id=|lang=               → #1942：每日新卡表格 {scope, lang, rows:[{category, preset, preset_name, deck, today, effective}]}；没设的值是 null；deck_id 和 lang 必须恰好给一个
PUT    /api/new-limits                              → #1942：body {deck_id|lang, category, scope:"preset"|"deck"|"today", value:0–9999|null}；null 清除（preset 不行）；返回同 GET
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
POST /api/review                                     → {card_id, rating, user_response?, op_id?, card_version?, client_session?} → {next_card, counts, transition, conj, conj_error?, replayed?}
   一次评分的所有写入是一个事务（#1748）。op_id（8–64 位 `A-Za-z0-9_-`，客户端生成）：同一个 op_id 再次提交不会重复评分，返回保存的结果并带 `"replayed": true`（next_card/counts 按当前状态重新计算）；同一个 op_id 但卡片/评分不同 → 409 `op_id_conflict`；该评分已被撤销 → 409 `op_undone`（不写入）。card_version（服务端随每张复习卡返回的 `version`）：与当前卡不符 → 409 `{"detail": "stale_card", "card": <当前卡>}`；不带则不检查（脚本、离线同步）。client_session：浏览器标签页 ID，限定撤销范围。op_id/client_session 格式错 → 400；卡片不存在 → 404。
GET  /api/review/peek?card_id=&rating=3&card_version= → {next_card, counts, transition}；与 /api/review 相同的会话参数，只预览、不保存任何东西（事务回滚，#1940）；版本不符 → 409 `stale_card`
POST /api/review/undo[?client_session=]              → {card, counts, stack_size}；撤销该 client_session（不带则整个账号）最新一条未撤销的评分，持久化在 `review_operations`，重启后仍有效，可连续撤销；无可撤销 → 404 `Nothing to undo`；该卡之后又被评分过或被其他操作改过（挂起、重置）→ 409 `card_changed`，该操作随即关闭但不回退（`undo_outcome='skipped'`，其评分仍有效），下一次撤销继续往更早的走；变位模式之后被别的标签页又评过则只回退卡片、不动该模式的状态；卡片已被删除 → 409 `card_deleted`（该操作随即关闭）。stack_size = 该范围内剩余可撤销条数
POST /api/review/requeue
POST /api/cards/{card_id}/bury | unbury | leech
POST /api/review/due-notify-check[?force=true]       → 复习收尾提醒检查（#701）；条件不满足时不发信也不算失败，返回判定明细
GET  /api/review/due-status                          → {due_now, later_today, last_due_in_s, other_due, ready, day}；只读，不发信、不改任何数据，Android 应用约每 15 分钟轮询（#1917），任何成员可用

# 暂停
POST /api/decks/{id}/toggle-all-suspension

# 故事 & 语音（均支持可选 ?lang=）
GET  /api/story/{deck_id}/{category}                 → 今日活跃故事（如无则生成）
POST /api/story/{deck_id}/{category}/regenerate ；GET .../history ；GET .../count（返回 `count`/`has_story`/`generating`/`estimated_tokens`，以及 `today_sentences`：这些卡的词里已有今天故事句子的词数，#1817，前端据此询问「用今天的句子 / 新故事」）
POST /api/story/{deck_id}/{category}/cancel          → 中止正在跑的生成（#828）；没有在跑返回 {cancelled:false}（不假装取消过）
GET  /api/tts-file ；POST /api/preload-session/{deck_id}/{category}
GET  /api/tts-progress/{deck_id}/{category} ；GET /api/story-progress/{deck_id}/{category}
POST /api/story-sentence/{id}/star                   → 给句子加星/取消，body {starred: bool}（#692）；句子不存在 404
POST /api/story-sentence/{id}/translation            → 补译缺失的德语翻译并写库（#1939）；已有则直接返回；句子不存在 404，翻译失败 502
GET  /api/stories[?lang=&limit=]                     → 所有生成过的故事，倒序（#1023）；不含句子；排除 category='again'
GET  /api/stories/{id}                               → 单篇故事 + 全部句子；不存在 404
GET  /api/sessions[?lang=&limit=]                    → 学习会话（#1023）：从 review_log 按 30 分钟停顿切分，不建表
GET  /api/starred-sentences[?lang=&limit=]           → 全部加星句子，附生成模式/模型/episode_id/牌组/来源 + story_id/has_prompt（#692、#697）
GET  /api/story-prompt/{story_id}                    → 生成该故事的完整提示词（#697）；故事不存在 404
                                                       **不能**写成 /api/story/{id}/prompt——GET /api/story/{deck_id}/{category} 注册在前会把它当 category='prompt' 吃掉

# 知识库 / 播客 / 有声书 / 信箱：已于 #1748 移除（/api/knowledge/*、/api/podcast/*、/api/audio/*、/api/mailbox/*、/save 全部删除；相关表已由一次性脚本 `deploy/alte-daten-loeschen.sh` 删除（2026-12-21 运行后脚本已删），#1752）
GET  /api/translate-selftest[?lang=zh&text=]          → 翻译通道自检（#1142）：逐条通道各问一次，返回 {working:[通道名], results:[{transport,ok,ms,result|error,cooldown_seconds?}]}
                                                       翻译全线静音时开这个页面——拦截页标题就在 error 里；lang 非法 → 400
POST /api/new-words                                   → body {text, lang?='zh', mode?='new'|'all'|'segments'} → {words:[{word,pinyin,definition_de,hsk}]}（#1006）；`segments` 只做分词，返回 `{words:[{word}]}`，不翻译、不查词条，非中文返回 `[]`（#1838）
POST /api/pinyin                                      → body {text}（≤20000）→ {pinyin}，按词分写、保留换行；GET /api/pinyin?text= → {syllables}（#1991）
                                                       只调 `annotate.annotate_summary()`（mode='new'，只调用方：复习听力提示滑块的中间档、与阅读模式同一个判定）不写第二套生词判定；空文本返回空表不算错误
                                                       mode='all'（#1018）→ `annotate.all_words()`：不按"是否生词"过滤，返回文本里**全部**切分出来的词（含已认识的），零 AI，翻译走 `translator.translate_batch()`
                                                       调用方：`static/app.js` 的 `_makeWordsTappable()`——Cmd/左滑显示全部释义（#996）第二遍渲染，用它给生词表以外的词也套上（不可点击的）释义 span；生词仍走第一遍，保留 ★List/✓Known 点词面板
GET/POST /api/known-words ；DELETE /api/known-words/{word} → 已认识词库（#710）：标记后 zh_annotate 不再当生词；不建卡不排程；DELETE 词不在表里返回 404（不假装成功）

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

# 语言错误（#1935，全部仅 owner；详见 language-errors.md）
GET  /api/language-errors[?lang=zh]                  → {connected, count, last_received_at, running, last_error, report: null | {analyzed_at, errors_analyzed, summary, top_errors:[{title,explanation,count,examples}], words:[{word,pinyin,meaning,reason,word_id|null}]}}；时间为 UTC ISO（带 Z）；未知语言 400
POST /api/language-errors/analyze                    → body {lang} → 202 {started:true}（后台运行）；未知语言/没有错误 400；正在运行 409
POST /api/language-errors/token                      → {token, ingest_url}（旧令牌立即作废）
POST /api/language-errors/ingest                     → body {errors:[{id,lang,occurred_at,wrong,correct,pinyin,explanation,message}]}（最多 500，超出 422）→ {received, added, skipped}；也接受 Authorization: Bearer <令牌>（仅此路径），错误令牌 401

# 其他
POST /api/import                                     → 触发 YAML 导入（Access class: owner）
GET  /add[?word=生态&day=today|tomorrow|list&lang=zh|fr] → 独立加词页（#668，可收藏/存主屏；不加载 app.js）；带 word 参数时打开即自动提交（#686，供 iOS 快捷指令用），提交后从地址栏抹掉该参数以免刷新重复扣费；lang（#726）每种语言一个快捷指令

# 书籍阅读器（#836）：已于 #1748（D13）移除（/api/books/* 全部删除 → 404；book* 表已由 #1752 删除）

# 信箱（#960）：已于 #1748 移除（/api/mailbox/* 全部删除）

# AI 词典（#746，详见「AI 词典页」节）
GET    /dict[?q=anordnen]                            → 独立词典页（不加载 app.js）；带 q 时打开即查询并抹掉参数
POST   /api/dict/lookup                              → body {query, lang?='zh', model?, replace_id?} → {id, created_at, query, result}
                                                       同步约 5–15 秒；query 空 / lang 非 zh / AI 关闭 → 400；解析失败 → 500 且**不写库**
                                                       replace_id（#777，Repeat 按钮）→ 覆盖该行而非新增；行不存在 → 404；失败时旧答案不动
POST   /api/dict/lookup-stream                       → 同上 body，流式（#1381）：text/event-stream，事件 {type:"delta",text} … 最后 {type:"done",record}（record 同 /lookup 返回）或 {type:"error",detail}
                                                       开流前的校验失败（空 query / 非法 lang / AI 关闭 / replace_id 不存在）仍是普通 HTTP 400/404；流内失败只发 error 事件且**不写库**
POST   /api/dict/warm                                → #1882：词典输入框获得焦点时预热 Codex，返回 {warming: bool}，不花 AI 调用
GET    /api/dict/history[?q=&limit=]                 → 历史列表（不含 result_json；q 对 query/headline 做 LIKE）
GET    /api/dict/history/{id} ；DELETE /api/dict/history/{id}  → 单条 / 删除；不存在均 404（不假装成功）
POST   /api/dict/chat                                → 无状态词典聊天（#1510）：body {messages:[{role,content}], lang, model?}（只保留最后 20 条，最后一条必须是非空 user，否则 400）
                                                       → {reply, entry|null, add[], model, id|null, history_text}；entry 非空时按 /lookup 同样入 dict_queries；解析失败 500 且不写库
GET    /api/quick-chats[?limit=] ；GET /api/quick-chats/{id}  → 快捷窗口聊天历史（#1584）：列表（无 turns，带 turn_count）/ 单个完整对话；不存在 404
PUT    /api/quick-chats                              → body {id?, lang, title?, turns[]}：整段对话 upsert，返回 {id, updated_at}；turns 空 / lang 非 zh|fr|es → 400；id 不存在 → 404；title 留空取首轮 user 前 80 字；只留最后 200 轮
DELETE /api/quick-chats/{id}                         → {ok:true}；不存在 404
GET    /quick                                        → Mac 快捷窗口页（#1510，不加载 app.js）
POST   /api/translate                                → #1933：body {text(≤5000), target, source?='auto'} → {text, detected|null}；Google Translate（不受 AI 开关限制），zh 映射为 zh-CN；text 空 / 语言代码不合法 → 400，超长 → 422，全部通道失败 → 502
GET    /translate                                    → Mac 翻译窗口页（#1933，不加载 app.js）；`?popup=1#q=…` = Android 选词小窗口（#1969）
POST /api/words/{id}/to-day                          → 词条详情页 → Today / → Tomorrow：body {day, confirm?, categories?}；只在 ★ List → 直接提升；已在学 → 先返回 needs_confirmation（含 entry_id、deck_path、previous_decks、`choices`:[{category, deck, repetitions}]，只列该语言开启的类别），confirm=true 才重置为新卡（同 #675/#888）。`categories`（#1923，listening/reading/creating 的非空列表，省略=全部）只重置所选卡片，其余保留牌组和进度；词没有任何卡 → 直接建卡，status `added`；卡全在回收站 → 409；词点击面板的 T / T+1 也走它
POST /api/add-word-ai                                → 界面内添加生词（#627）；body {word_zh, day?:today|tomorrow|list, lang?:zh|fr}（#636、#677；#715 起界面一律传 list，接口三值仍有效；lang 见 #726，已存在的词按 entries.lang 落点、不听该参数）；新词返回 {job_id}，已有词直接返回 {status}。已有词 + today/tomorrow 时可带 `categories?`（#1923，含义同上一组 `/to-day`；list 时忽略），needs_confirmation 返回里带 `choices`；已有词没有任何卡 → status `added`。**全应用唯一的加词入口**（#643）：顶栏 ＋、播客生词表格、复习界面长按菜单都走它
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
GET  /api/browse-words[?lang=][&offset=&limit=] ；GET /api/search-words?q=[&lang=]  → Browse 页的词表/搜索（#815）：按 **entries.lang** 过滤（不是 decks.lang——无卡片的 reference 词条也要出现），不传则返回全部；前端还按语言过滤侧栏牌组树、非中文时隐藏 Hanzi 区。**分页（#1775）**：不带 `limit` 返回旧的完整数组（按 word_zh 排序）；带 `limit`（夹到 1..2000）返回 `{words, total, offset}`，按**词条**分页、`id DESC`（最新在前），同一词的卡片不会被切到两页。前端先取 300 条立刻渲染，再按 1000 条一页补齐
DELETE /api/word/{id}                                → Browse 单行 🗑：硬删除词条及其全部卡片（级联，不进垃圾桶）；不存在返回 404（不假装成功）
GET  /api/stats ；/api/retention ；/api/card-evolution（均支持 ?lang=）
```

---
