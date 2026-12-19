# 笔记本模式：本地 + 离线

> 从 `CLAUDE.md` 原文搬来（#1739）。改这一块之前先读完本文件；改完的架构决策写回这里。

## 笔记本模式：本地 + 离线（议题 #612、#625）

笔记本上跑一份完整的应用，像 Anki 桌面版。**服务器永远是主库**，笔记本是副本。

```bash
bash run.local.sh            # 日常（2026-08-04 起，#625）：有网全功能，断网自动降级
bash run.offline.sh          # 飞机上：硬离线，连探测都不做
# 同步：界面顶栏 ⟳ 按钮，或者命令行
bash sync_offline.sh sync    # 日常：先推后拉，一步到位
bash sync_offline.sh pull    # 只拉不推（放弃本地改动）
bash sync_offline.sh push    # 只推不拉，推完归档本地库
```

两种模式共用 `data/offline.db`，在家同步好直接带上飞机。

### 两种模式的区别

- **`LOCAL_MODE=1`（`run.local.sh`，#625）**：日常实例。有网时 AI 故事、edge-tts 生成、翻译全部可用；断网后自动降级成下面 `OFFLINE_MODE` 的行为，**不用重启**。判断靠 `offline.network_available()`：带缓存的 TCP 探测（在线缓存 60 秒、离线 10 秒，超时 1.5 秒，探测目标 `LOCAL_MODE_PROBE_HOSTS`，默认 DeepSeek + Bing 语音端点——在中国不用 VPN 就能连）
- **`ai_disabled()` 必须是函数不能是常量**：原来 `routes/utils.DISABLE_AI` 是模块级常量，进程启动时就冻死了，本地模式下 Wi-Fi 回来也解不开。改函数时 story/review/podcast 的调用点都要跟着改
- **`OFFLINE_MODE=1`（`run.offline.sh`）**：飞机专用的硬开关，保留不变——需要"绝不发出站连接"的保证，连探测都不做。隐含 `DISABLE_AI`；TTS 只读 `data/tts/` 缓存，未命中抛 `tts.NotCachedOffline` → `/api/tts-file` 返回 404。**关键**：无网时 edge-tts 的 WebSocket 会挂到超时，拖死整个请求，所以缓存未命中必须立刻失败
- 故事沿用同步下来的那一份（`DISABLE_AI` 分支本来就是"有缓存就返回、没有就返回 None"）；Again 单句重生成自动跳过
- `GET /api/mode` → `{offline, local, hard_offline}`；`offline` 是**实时值**，本地模式下前端每 60 秒轮询一次，翻转时重放 `showView(_currentView)` 让 Regenerate 按钮跟着出现/消失
- `PORT` 环境变量（默认 8000）让离线实例跑 8001，不占用 Daniel 浏览器连的端口

### 同步

- **界面一键同步（#625）**：顶栏 ⟳ 按钮 →`POST /api/sync/start[?mode=sync|pull]` 起后台线程跑 `sync_offline.sh`，`GET /api/sync/progress` 逐行回传脚本的中文分步日志，成功后失效队列缓存 + 重读日界点 + 清空探测缓存，前端整页刷新（库文件已经被换掉了）。**这两个路由只在 `LOCAL_MODE`/`OFFLINE_MODE` 下注册**（`main.py`）——服务器上必须根本不存在，误调一次就会用某份笔记本快照覆盖生产
- **合并被拒时要有出路**：无令牌（手工拷贝的库）或令牌已轮换（推过一次了）时 merge 会拒绝，这是对的，但用户会永远卡住。`mode=pull` 是逃生口：只下载、覆盖本地。前端只在日志里出现 `sync token` 时才显示 ⤓ 按钮，并用 `showConfirm` 明说未同步的复习会丢失
- **同步只合并 `cards` + `review_log` 两张表**（`scripts/offline_sync_server.py`，纯标准库，通过 ssh stdin 管道执行，不依赖服务器已部署该版本）。离线期间服务器 cron 仍在写入（播客单集、预生成故事、成本日志），整库对拷会毁掉这些数据——**绝不整库覆盖**
- **同步令牌**（`app_settings.offline_sync_token`）：`pull` 时写入服务器并随快照带走，`push` 时两边必须一致，合并后轮换 → 同一份离线库无法重复 push；手工拷贝的库没有令牌，直接拒绝
- **冲突按 `cards.last_review` 谁晚谁赢**（#625）：原来笔记本无条件覆盖服务器，飞机上没问题，但本地模式变日常后，手机上复习完再一同步就静默丢进度。`review_log` 两边的记录始终都保留，所以调度输了的那次复习仍然进统计
- **下载先落 `.incoming` 再 `mv` 就位**（#625）：应用可能正开着这个库，`scp` 直接覆盖会让它好几秒读到写了一半的文件；rename 是原子的。换库后还要删掉可能残留的 `-wal`/`-shm`/`-journal`，旧日志套新库会直接损坏数据
- **传输量优化**（实测链路 ~2.7 MB/s，整个 pull 十几秒；这两项优化仍然保留，只是并非为了救命）：
  - 快照**瘦身**：`prepare` 在快照上（不动生产库）清空 `api_call_log`、`podcast_episodes.transcript_*`、`stories.prompt_text` 再 VACUUM → 29.6 MB 降到 18.5 MB。`prepare … --full` 可保留全部
  - 音频**按需**：`scripts/offline_tts_manifest.py` 从拉下来的库算出真正会用到的语音（故事句子 `sentence_zh` + 到期词 `word_zh`，前端只请求这两种），再与服务器实际存在的文件取交集 → 一百多个文件 / 几 MB，而不是整个 118 MB 的 `data/tts/`。**必须取交集**，否则 rsync 会为缺失文件返回非零码，`set -e` 会中断整个脚本

### 多用户模式下（#1748，T41/T51）

- **离线同步只属于 owner**：`routes/sync.py` 只在 `LOCAL_MODE`/`OFFLINE_MODE` 下注册（`main.py`），且整个 router 带 `web_auth.require_owner`——多用户模式下别的账号调不了
- `sync_offline.sh` 通过 ssh 把 `scripts/offline_sync_server.py` 喂给服务器，只合并进 `$REMOTE_DIR/data/srs.db`，也就是 owner 账号原地收编的那份库（D1）；成员账号的库（`data/users/<id>/srs.db`）不在同步范围内
- 成员的"离线"只意味着浏览器断网后用同一个 `op_id` 重试评分，服务器保证只落一条复习（`tests/test_scenario_m.py`）
- 已知问题（未修）：`sync_offline.sh` 默认 SSH 目标是 `biang@…`，而自 #1730 起服务器用户 `biang` 不能 SSH 登录，所以默认值连不上；要用就用 `ANKI_SERVER` 指向可登录的目标

### 改这些脚本时的坑

- **中文提示里紧跟变量必须写 `${VAR}`**：`"…下载到 $LOCAL_DB（约 7 MB）"` 会让 bash 把全角括号的字节也算进变量名，配合 `set -u` 直接退出（#619）。这个仓库的脚本提示全是中文，极易踩
- **脚本改动必须实机跑一遍，`bash -n` 不够**：它只查语法，`set -u` 的 unbound variable、选项不被支持（#617）都要到运行时才暴露。离线同步脚本用 `ANKI_REMOTE_DIR=/tmp/xxx`（服务器上的副本靶子）+ `ANKI_LOCAL_DB=/tmp/yyy.db`（临时本地库）就能安全演练，**两个都要设**——只设前者会给真的 `data/offline.db` 盖上演练令牌，之后它再也推不回生产库了
- **rsync 只能用两边都支持的选项**：脚本跑在 Daniel 的 macOS 上，系统自带的是 **openrsync**，不认 GNU 的 `--info=progress2`（#617 因此挂掉）。用 `--progress`。凡是只在服务器上验证过的命令，都要想一想 Mac 上是不是同一个实现
- 测试见 `tests/test_offline_sync.py`

---
