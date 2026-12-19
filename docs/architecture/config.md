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
| `AI_DAILY_BUDGET_USD` | `0.50` | 多用户（#1748，T43）：每个**非 owner** 账号每天的 AI 预算（美元）。按德国时间的日历日（午夜到午夜，不是 `anki_today()` 的凌晨 5 点分界）累计该账号自己 `api_call_log` 的费用；用完后 `ai._call_api`/`_stream_api` 在联系任何提供商前抛 `BudgetExceeded`，HTTP 返回 429 `{code: "ai_budget_exceeded", detail}`。owner 与单用户模式不限 |
| `MEMBER_AI_MODELS` | `gpt-6-luna` | 多用户（#1748，审查发现 5）：**非 owner** 账号可用的模型，逗号分隔。请求其他模型时 `limits.effective_model` 换成列表第一个（`_call_api`/`_stream_api` 都经过它），因为预算是调用前检查的，一次贵模型调用就能大幅超支。前端对成员隐藏搜索框的模型选择。owner 与单用户模式不受限 |
| `TTS_DAILY_NEW_CHARS` | `20000` | 同上：每个非 owner 账号每天**新合成**（未缓存）语音的字符数；超出后 `/api/tts-file` 对未缓存文本返回 429 `tts_limit_exceeded`，已缓存音频照常提供。用量查询 `GET /api/account/limits`（`limits.py`） |
| `ACCOUNTS_DB` | `data/accounts.db` | 多用户控制数据库（账号、邀请、会话、审计） |
| `USERS_ROOT` | `data/users` | 新账号的数据目录：`<USERS_ROOT>/<账号 id>/srs.db` 与 `files/` |
| `TRUST_PROXY` | 空 | 设为 `1` 时登录限流的客户端键取 `X-Forwarded-For` 最后一项（Caddy 追加的真实地址）；否则用连接地址 |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_USERNAME` / `SMTP_PASSWORD` / `SMTP_FROM` | 可选 | 播客爬虫（#479）邮件通知用；`SMTP_PORT` 默认 587（STARTTLS）；未配置时跳过发信，记日志，不算失败 |
| `SPOTIFY_CLIENT_ID` / `SPOTIFY_CLIENT_SECRET` | 可选 | 播客爬虫用 Spotify Web API 搜索单集链接；未配置时退化为 Spotify 搜索链接 |
| `PUBLIC_BASE_URL` | 空 | 邀请/找回链接的域名前缀（`scripts/accounts.py` 与管理接口；管理接口未设置时用请求的域名）。旧的播客通知用法已随功能移除 |
| `SIGNAL_ACCOUNT` / `SIGNAL_CLI_PATH` | 可选 | 播客爬虫（#521）Signal 通知用，**以及**知识库 Signal 分享入口（#749）的收件用；`SIGNAL_ACCOUNT` 是 Daniel 关联设备所属号码（如 `+49…`），`SIGNAL_CLI_PATH` 默认 `signal-cli`；`SIGNAL_ACCOUNT` 未配置时发送/收件都跳过，记日志，不算失败。一次性 signal-cli 安装/扫码关联步骤见 `scripts/README.md`（两个用途共用同一次关联，不用配两遍） |
| `ALIBABA_CLOUD_ACCESS_KEY_ID` / `ALIBABA_CLOUD_ACCESS_KEY_SECRET` | 可选 | 播客爬虫（#498）通义听悟（转录主力）用的阿里云 AccessKey；未配置时自动跳过，落到 Whisper/NotebookLM |
| `TINGWU_APP_KEY` | 可选 | 播客爬虫（#498）通义听悟控制台创建的应用 AppKey；与上面两个 AccessKey 变量任一缺失都会跳过听悟。一次性开通步骤见 `scripts/README.md` |
| `KNOWLEDGE_IMAP_HOST` / `KNOWLEDGE_IMAP_PORT` | 可选 | 知识库邮件收件（#655）的 IMAP 服务器；端口默认 `993`（SSL） |
| `KNOWLEDGE_IMAP_USER` / `KNOWLEDGE_IMAP_PASSWORD` | 可选 | 知识库邮件收件（#655）专用邮箱的登录凭据；三者（含上面两个变量）任一未配置时 `scripts/knowledge_mail_check.py` 直接跳过，不连接 |
| `KNOWLEDGE_MAIL_ALLOWED_SENDERS` | 已废弃 | #960 起自动处理哪些发件人由库里的 `mail_senders.auto_process` 开关决定（📬 Mailbox 里逐个发件人点开），不再读这个变量。设了也没有任何作用 |
| `GROQ_API_KEY` | 可选 | Instagram Reel 转录（#750）的主力，Groq `whisper-large-v3-turbo`（约比 OpenAI 便宜 9 倍、快 10 倍）；未配置时自动回退已有的 OpenAI `whisper-1`（`OPENAI_API_KEY`），只是单价贵约 9 倍——不是本功能能否使用的前提。获取方式见 `scripts/README.md` |
| `INSTAGRAM_COOKIES_FILE` | `data/instagram_cookies.txt` | Instagram Reel 摄取（#750）用的登录态 cookies（Netscape 格式，`yt-dlp --cookies`）；文件不存在时公开 Reel 仍会尝试下载，不一定成功。会过期，过期时的错误信息会明说，一次性导出步骤见 `scripts/README.md` |
| `YT_DLP_PATH` | `yt-dlp` | Instagram Reel 摄取（#750）用的 yt-dlp 可执行文件路径；系统级命令行工具（同 `ffmpeg` 的处理方式），装在非默认位置时指过去 |
| `YOUTUBE_COOKIES_FILE` | `data/youtube_cookies.txt` | 有声书摄取（#1054）从 YouTube 下载音频用的登录态 cookies（Netscape 格式，同 `INSTAGRAM_COOKIES_FILE`）。**服务器的机房 IP 被 YouTube 拦**（2026-09-05 实测：`Sign in to confirm you're not a bot`，即字幕 API 那个 `RequestBlocked` 在下载侧的同一件事），没有 cookies 基本下不动；文件不存在时仍会尝试，失败信息会明说可能缺 cookies 或已过期。导出步骤见 `scripts/README.md` |
| `WHISPER_CPP_PATH` | `whisper-cli` | 听读模式本地转录（#1053）用的 whisper.cpp 可执行文件；系统级工具（同 `ffmpeg`/`yt-dlp`），未安装时该路径自动跳过并报可读原因。一次性编译步骤见 `scripts/README.md` |
| `WHISPER_CPP_MODEL` | `/opt/whisper.cpp/models/ggml-large-v3-q5_0.bin` | 同上，量化模型文件路径 |
| `WHISPER_CPP_MODEL_FAST` | `…/ggml-base.bin` | 文本锚定对齐（#1051/#1074）专用的小模型：那条路上 ASR **只提供时间轴**，文字会被已有的正确转录整个替换掉，所以模型糙一点完全没关系，换来的是快十倍以上。文件不存在时回落默认模型并 warning |
| `AUDIO_ASR_PROVIDER` | 按凭据自动选 | `openai`（`whisper-1`，$0.36/小时）或 `groq`（`whisper-large-v3-turbo`，$0.04/小时）。不设时：有 `OPENAI_API_KEY` 就用它，否则用 Groq，都没有才报错。有声书自 #1090 起默认走云端——本地 whisper.cpp 在这台机器上比实时慢 4–6 倍，不实用 |

注意：uvicorn 直接启动不建表——测试前先手动 `database.init_db()`（`run.sh`/`main.py` 会自动处理）。

---
