# 语言错误分析（#1935）

外语错误 → 每天分析一次 → 「常犯错误」和「不会的词」。

## 数据流

1. owner 的 Mac 上有一个钩子（hook），收集他外语句子里的纠正
2. Mac 用只写令牌把它们发到 `POST /api/language-errors/ingest`（每次最多 500 条；按 `id` 去重，不可用的条目跳过并计数）
3. 存进 **owner 账号**的 `language_errors` 表（`database/language_errors.py`）
4. 服务器按语言分析，报告存进 `language_error_reports`（每种语言一行）
5. `GET /api/language-errors?lang=` 给前端

代码：`language_errors.py`（令牌、接收、调度、视图）、`ai.analyze_language_errors`、`routes/language_errors.py`。

## 只限所有者

四个接口都是 `require_owner`。每日循环只处理 owner 账号（`MULTI_USER=1` 时由 `main.py` 的 lifespan 启动）。

## 令牌

- `POST /api/language-errors/token` 生成 `bbmle_…`，控制库里只存 sha256（`control_settings.language_error_token_sha256`）。重新生成即作废旧令牌，明文只在返回时出现一次
- 只在 ingest 这一个路径上有效（`web_auth.WebAuthMiddleware`）；错误的令牌 → 401；不带 Bearer 时走正常登录
- 单用户模式下没有这条令牌通道

## 每日分析规则

- 循环每 10 分钟检查一次（启动 2 分钟后第一次）
- 一种语言到期的条件：有错误；最后一次接收距今至少 5 分钟（导入是分批到的）；上次失败的话距上次尝试至少 6 小时；并且（还没有报告，或者：德国时间 05:00 以后、上次分析在今天以前、之后又收到了新错误）
- 输入：最新的 250 条错误、其中最新的 80 条不同原话、上次的错误标题、已标记为「认识」的词（排除）
- 模型：`LANGUAGE_ERROR_MODEL`，默认 `gpt-6.2-sol`，推理强度 low，purpose `language_error_analysis`。走订阅还是 API 由 owner 的 AI backend 设置决定
- 整句说德语不算错误，只有混在外语句子里的德语/英语词才说明缺词
- 次数和例子由代码从真实错误算出，不信模型的数字。回答格式不对 → 报错，**旧报告保留**，原因写进 `last_error`
- 读取时再过滤：之后标记为认识的词、分析时不在词库而之后加进去的词不再显示

## 隐私

原话和错误只进 owner 自己的数据库，以及发给 Codex/AI 提供商做分析（提示词和回答照常记在 owner 库的 `api_call_log`）。**绝不写进日志。**
