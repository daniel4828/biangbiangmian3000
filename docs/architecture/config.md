# 启动、CLI 与环境变量

> 从 `CLAUDE.md` 原文搬来（#1739）。改这一块之前先读完本文件；改完的架构决策写回这里。

## 启动、CLI 与环境变量

```bash
bash run.sh          # 生产启动（读取 .env，清理 8000 端口）——服务器上由 systemd 代替
bash run.dev.sh      # 开发启动（DB_PATH=data/dev.db，DISABLE_AI=1）
bash run.local.sh    # 本地模式启动（LOCAL_MODE=1，端口 8001）——见"笔记本模式"
bash run.offline.sh  # 硬离线启动（OFFLINE_MODE=1，DB_PATH=data/offline.db，端口 8001）——见"笔记本模式"
python main.py import                # 导入 imports/ 下的 YAML（目录需存在）
python main.py status [--deck X]     # 显示每个牌组/类别的到期数量
```

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `ANTHROPIC_API_KEY` | 必填 | Claude API 密钥 |
| `DEEPSEEK_API_KEY` / `ZHIPU_API_KEY` / `QWEN_API_KEY` | 可选 | 其他 AI 提供商密钥 |
| `OPENAI_API_KEY` | 默认 AI 功能需要 | 全应用默认 `gpt-6-luna`；briefing 管线可用 `BRIEFING_MODEL` 覆盖，自动回退顺序为 `gpt-6-luna` → `gpt-5.6-luna` → `gpt-5-mini`。旧模型仍可手动选择，历史价格记录保留 |
| （上面几个 AI 密钥） | — | owner 也可以在 Settings → AI access 里更换（#1911）：先测试，再原子改写仓库根目录的 `.env`（其他行一个字节不动）并更新运行中进程的环境变量，不用重启。Codex 订阅的重新登录也在同一页 |
| `LANGUAGE_ERROR_MODEL` | `gpt-6.2-sol` | 语言错误每日分析（#1935）用的模型，见 `language-errors.md` |
| `DB_PATH` | `data/srs.db` | 数据库路径（开发用 `data/dev.db`） |
| `DISABLE_AI` | `0` | 设为 `1` 跳过 AI 故事生成 |
| `OFFLINE_MODE` | `0` | 设为 `1` 进入硬离线模式（#612）：隐含 `DISABLE_AI`，TTS 只读缓存，零网络请求，连探测都不做 |
| `LOCAL_MODE` | `0` | 设为 `1` 进入本地模式（#625）：有网全功能，断网自动降级为离线行为 |
| `LOCAL_MODE_PROBE_HOSTS` | `api.deepseek.com,speech.platform.bing.com` | 本地模式判断有没有网时探测的主机（443 端口，任一连通即算在线） |
| `ANKI_LOCAL_DB` | `data/offline.db` | 同步脚本的本地库路径；配合 `ANKI_REMOTE_DIR` 做演练时必须一起设 |
| `PORT` | `8000` | 服务监听端口（`run.offline.sh` 用 8001） |
| `APP_TIMEZONE` | `Europe/Berlin` | 应用进程时区（#1456）；空值 = 用系统时区 |
| `LOG_LEVEL` | `INFO` | 日志级别（`DEBUG` 输出详细日志） |
| `DEV_CLEAR_DB` | `` | 设为任意值启动时清空数据库——生产环境绝不要设置 |
| `AUTH_USERNAME` / `AUTH_PASSWORD` | 可选 | 两者都设置时启用登录保护（保护所有路径，`/login` 除外）。主流程是 HTML 表单登录 + 一年期签名 Cookie（#666），Basic Auth 保留作 curl/脚本的回退 |
| `MULTI_USER` | 空 | 设为 `1` 启用多用户（#1748）：账号来自 `ACCOUNTS_DB`，`AUTH_USERNAME/PASSWORD` 被忽略（设了会在启动日志里警告）；登录用 Cookie `bbm_session`（不透明令牌，服务端存哈希），Basic Auth 用账号用户名+密码（限流，不建会话）。未设置时行为与以前完全一致 |
| `AI_DAILY_BUDGET_USD` | `0.50` | **仅作回退**：owner 在界面里设的账号值/默认值优先（#1859，`usage_limits.py`）。多用户（#1748，T43）：每个**非 owner** 账号每天的 AI 预算（美元）。按德国时间的日历日（午夜到午夜，不是 `anki_today()` 的凌晨 5 点分界）累计该账号自己 `api_call_log` 的费用；用完后 `ai._call_api`/`_stream_api` 在联系任何提供商前抛 `BudgetExceeded`，HTTP 返回 429 `{code: "ai_budget_exceeded", detail}`。owner 与单用户模式不限 |
| `AI_MAX_CONCURRENT` | `4` | 多用户（#1748，审查 S2）：每个**非 owner** 账号同时进行的 AI 调用数上限（`limits.ai_slot()`，`_call_api` 持有到返回，`_stream_api` 持有到生成器结束或被关闭）。超出的请求最多等 180 秒（默认 4：故事分块并行 3 个、时态批次并行 4 个，低于这个会让成员自己的生成失败），仍拿不到名额就抛 `AIBusy`，HTTP 返回 429 `{code: "ai_busy", detail: "Too many AI requests at once. Try again in a moment."}`。owner 与单用户模式不限。同一次修改：多用户模式下没有账号时 `limits.is_limited()` 视为受限（失败即关闭）；被中断的流式调用按估算值（约 3 字符 = 1 token）记入 `api_call_log`；词典请求有输入上限（查询 500 字、聊天单条 8000 字、最多 100 条）；多用户模式下 `/docs`、`/redoc`、`/openapi.json` 关闭 |
| `MEMBER_AI_MODELS` | `gpt-6-luna` | 多用户（#1748，审查发现 5）：**非 owner** 账号可用的模型，逗号分隔。请求其他模型时 `limits.effective_model` 换成列表第一个（`_call_api`/`_stream_api` 都经过它），因为预算是调用前检查的，一次贵模型调用就能大幅超支。前端对成员隐藏搜索框的模型选择。owner 与单用户模式不受限 |
| `TTS_DAILY_NEW_CHARS` | `20000` | **仅作回退**：界面里的账号值/默认值优先（#1859）。同上：每个非 owner 账号每天**新合成**（未缓存）语音的字符数；超出后 `/api/tts-file` 对未缓存文本返回 429 `tts_limit_exceeded`，已缓存音频照常提供。用量查询 `GET /api/account/limits`（`limits.py`） |
| `MEMBER_CODEX_DAILY_PCT` | `10` | **仅作回退**：界面里的账号值/默认值优先（#1859）。多用户（T66，D14）：每个**非 owner** 账号每天可用的 owner Codex 订阅 5 小时窗口的百分比。成员的 GPT 调用走订阅（`ai.gpt_backend()`：owner 开关 `members_use_subscription` 开且 Codex CLI 存在），每次调用前 `codex_quota.check_quota()`，用完抛 `CodexQuotaExceeded`（429 `{code: "codex_quota", detail: "Today's AI share is used up."}`），**不回退到付费 API**；订阅调用本身失败（`CodexError`）才回退付费 API 并受美元预算约束。owner 与单用户不限 |
| `MEMBER_CODEX_GRANT_PCT` | `10` | 同上：owner 批准一次「再要一点」请求后，该成员当天额外获得的百分比（每个已批准请求叠加一次） |
| `CODEX_TOKENS_PER_PERCENT` | `50000` | 同上：加权 token → 订阅窗口 1 % 的初始换算系数（加权 token = 输入−缓存 + 0.1×缓存 + 输出）。运行中由速率限制快照校准（`codex_quota.note_rate_limits`：同一窗口 `usedPercent` 上升 ≥2 点时 `新 = 0.7×旧 + 0.3×(期间所有账号 token / 上升点数)`，限制在 `CODEX_MIN_TOKENS_PER_PERCENT`–5000000；样本小于当前系数的 0.5 倍视为 owner 在别处（CLI/其他应用）的用量，忽略但仍重置计数器与快照），学到的值存在控制库 `control_settings.codex_tokens_per_percent`，优先于本环境变量 |
| `CODEX_MIN_TOKENS_PER_PERCENT` | `20000` | 换算系数的下限（防止 owner 在别处的用量把系数一路压低、缩小成员的每日份额）；上限固定 5000000 |
| `BBM_MATRIX_TOKEN` | （空） | 多用户（T66）：Postbote 的 Matrix 机器人 `@bbm` 的访问令牌。为空时 `matrix_bridge` 完全关闭（成员仍可请求，owner 只能在 设置 → People 里批准）。已由一次性脚本 `deploy/bbm-chat-einrichten.sh` 写入生产 `.env`（2026-12-21 运行后脚本已删），**不入库** |
| `BBM_MATRIX_ROOM` | （空） | 同上：房间「🀄 BBM」的 room id。请求发到这里；Daniel 在该房间回复 `ok`/`nein`（回复原消息，或房间里只有一个待定请求时直接写）即批准/拒绝。轮询约每 60 秒一次，进度存于控制库 `control_settings.matrix_since_ts` |
| `BBM_MATRIX_URL` | `http://127.0.0.1:8008` | 同上：Synapse 地址（同一台服务器） |
| `BBM_MATRIX_DANIEL` | `@daniel:danielschreiber.eu` | 同上：唯一能批准/拒绝的 Matrix 用户；其他人的消息一律忽略 |
| `ACCOUNTS_DB` | `data/accounts.db` | 多用户控制数据库（账号、邀请、会话、审计） |
| `USERS_ROOT` | `data/users` | 新账号的数据目录：`<USERS_ROOT>/<账号 id>/srs.db` 与 `files/` |
| `TRUST_PROXY` | 空 | 设为 `1` 时登录限流的客户端键取 `X-Forwarded-For` 最后一项（Caddy 追加的真实地址）；否则用连接地址 |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_USERNAME` / `SMTP_PASSWORD` / `SMTP_FROM` | 可选 | 复习收尾提醒（#701）发邮件用（`mailer.py`，收件人 `NOTIFY_EMAIL_TO`）；`SMTP_PORT` 默认 587（STARTTLS）；未配置时跳过发信，记日志，不算失败 |
| `PUBLIC_BASE_URL` | 空 | 邀请/找回链接的域名前缀（`scripts/accounts.py` 与管理接口；管理接口未设置时用请求的域名）。旧的播客通知用法已随功能移除 |
| `ALIBABA_CLOUD_ACCESS_KEY_ID` / `ALIBABA_CLOUD_ACCESS_KEY_SECRET` | 可选 | 只剩一个用途：`ai._get_alibaba_balance()` 查阿里云账户余额（#580，费用页）；未配置时跳过。转录用途已随 #1748 移除 |

已随 #1748 移除的功能所用变量（`SPOTIFY_CLIENT_ID`/`SPOTIFY_CLIENT_SECRET`、`SIGNAL_ACCOUNT`/`SIGNAL_CLI_PATH`、`TINGWU_APP_KEY`、`KNOWLEDGE_IMAP_HOST`/`PORT`/`USER`/`PASSWORD`、`KNOWLEDGE_MAIL_ALLOWED_SENDERS`、`GROQ_API_KEY`、`INSTAGRAM_COOKIES_FILE`、`YOUTUBE_COOKIES_FILE`、`YT_DLP_PATH`、`WHISPER_CPP_PATH`/`WHISPER_CPP_MODEL`/`WHISPER_CPP_MODEL_FAST`、`AUDIO_ASR_PROVIDER`）不再读取，服务器 `.env` 里留着也无害。
注意：uvicorn 直接启动不建表——测试前先手动 `database.init_db()`（`run.sh`/`main.py` 会自动处理）。

## 静态文件缓存（#1764）

- **HTML 页面**（`/`、`/add`、`/dict`、`/quick`、登录/邀请/找回页）：`Cache-Control: no-cache` + `ETag`。浏览器可以保存，但每次都要问一下服务器；页面没变就回 304，不传内容。
- **服务器给 HTML 里每个 `/static/…` 链接自动加 `?v=<内容哈希>`**（文件内容 sha256 的前 10 位，`static_assets.py`；按文件 mtime+大小缓存）。HTML 源文件里写不带 `?v=` 的干净路径即可。
- **哈希匹配的请求**（`/static/x.js?v=<当前哈希>`）：`Cache-Control: public, max-age=31536000, immutable`，缓存一年。文件一改哈希就变、URL 就变，所以部署后下次打开页面立刻拿到新文件。没带 `v` 或哈希对不上的请求仍是 `max-age=60, must-revalidate`（#513）。
- **不再需要手动改 `?v=` 版本号。** 新增静态文件只要在 HTML 里按 `/static/…` 引用就行；JS 里动态拼的 `/static/` 路径不会被改写，也就不享受长缓存。

---
