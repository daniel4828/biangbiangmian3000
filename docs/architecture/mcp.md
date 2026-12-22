# MCP 服务器与 OAuth（在 Claude / ChatGPT 聊天里学卡片，#1864）

> 改这一块之前先读完本文件；改完的架构决策写回这里。

## 设计

用户在聊天里（文字或语音）让 AI 取今天到期的卡片、一起练习、回传评分，也能查词、加词、改词、删词。**调度仍然全部在服务器**，AI 只负责陪练和给出评分。

### MCP（`routes/mcp.py`，`POST /mcp`）

- 手写 JSON-RPC，**不依赖 `mcp` 包**；无状态，直接回 JSON
- 两代协议都支持：`initialize`（到 2025-11-25 为止）和 2026-07-28（`server/discover`）
- 工具：`get_overview`、`get_due_cards`、`submit_reviews`、`undo_last_review`、`get_word`、`search_words`、`add_words`、`get_add_status`、`update_word`、`manage_card`、`delete_word`
- `review_id` = 卡片 id + `card_version`：过时的卡片会被拒绝，重发的同一批不会评两次分
- 评分走 `review._commit_review`，与 `/api/review` 是同一个事务；`client_session` 记为 `"mcp"`
- 一批评分之后让内存里的复习队列失效
- 这里评 Again **不会**触发句子重新生成

### OAuth（`oauth.py`、`routes/oauth.py`，表 `oauth_*` 在 `accounts.db`）

- 动态客户端注册（DCR）、PKCE S256、只接受公开客户端
- 注册是开放的，所以重定向地址有严格白名单：`claude.ai`、`claude.com`、`chatgpt.com`、本机回环
- access token 1 小时；refresh token 180 天滑动有效并轮换，旧的有 60 秒宽限，之后再用旧的 = 撤销整个连接
- 令牌**只能用于 `/mcp`**；Cookie 和 Basic 在 `/mcp` 上一律无效
- 改密码、找回密码、停用账号都会撤销全部连接
- 只在 `MULTI_USER=1` 时启用，否则 404
- 不做 CIMD：服务器得去抓外部 URL（SSRF 风险）

用户在 Settings → Account → 「Claude & ChatGPT」查看地址和断开连接（`static/js/settings.js`，`GET/DELETE /api/account/connections`）。

## 怎么连接

- **Claude：** Settings → Connectors → Add custom connector → URL 填 `https://<域名>/mcp`
- **ChatGPT：** 打开 developer mode，新建 app，填同一个 URL，认证选 OAuth。哪些套餐能用写入类工具的规则经常变，看 OpenAI 的帮助页。语音模式里的确认要在屏幕上点

## 坑

- 元数据里的 `resource` 必须与用户填的 URL **完全一致**，所以如果设了 `PUBLIC_BASE_URL`，它必须是公开域名
- 新增工具会改变 `tools/list`，客户端可能需要重新连接或刷新
