# scripts/

> 播客、听读/有声书、转录（听悟/Whisper/Groq/yt-dlp）、邮件与 Signal 收件、Instagram/YouTube cookies、知识库相关脚本（`podcast_check.py`、`knowledge_mail_check.py`、`signal_check.py`、`audio_worker.py`、NotebookLM 与 signal-cli 安装说明）已随 #1748 删除，文件不存在，这里的对应章节也已移除。

## morning_pregen.py（issue #420，issue #458 重构）

新闻 / 简报模式的故事生成很慢（多次串行 AI 调用），Daniel 早上打开页面时
不想等。这个脚本对**运行中的服务器**发一次 `POST /api/pregen-today` 请求，
由服务器端"重复最近一天真正用过的故事键"：

- 服务器找到最近一天（今天除外，最多回看 14 天）所有真正生成过的故事键
  `(deck_id, category, lang)`——即 Daniel 昨天实际复习用到的牌组/类别/模式
  组合（包括 briefing/news 等聚合牌组模式），各键沿用上次的生成参数
  （mode/topic/grammar 等；news/briefing 的 articles 被丢弃，重新抓当天新闻）
- 每个键：今天已有缓存故事→跳过；没有到期卡→跳过；否则同步生成故事并
  预热 TTS 音频缓存
- 旧版（#420）遍历全部叶子牌组、一律用默认 `mode="story"` 生成——每天产出
  大量没人看的故事，真正用到的聚合牌组反而漏掉，已废弃

只依赖 Python 标准库（`urllib.request`、`base64`、`json` 等），不需要安装
任何依赖，本地（launchd）和服务器（cron，见 issue #417）都可以直接用同一
份脚本。

### 前提

- 服务器（`bash run.sh` 或对应 systemd 服务）必须已经在运行——脚本只发
  HTTP 请求，不会自己启动服务器。
- 服务器串行处理各键（新闻/简报模式可能耗时数分钟，脚本设置了 15 分钟
  超时），单键失败只记录错误、不中断整体；脚本把返回的汇总
  （generated / skipped_cached / skipped_no_due / failed）逐项打印。

### 用法

```bash
# 默认连接本机 8000 端口
python scripts/morning_pregen.py

# 指定服务器地址
BASE_URL=http://127.0.0.1:8001 python scripts/morning_pregen.py

# 如果服务器加了 HTTP Basic 认证（配合认证相关 issue）
AUTH_USERNAME=daniel AUTH_PASSWORD=xxxx python scripts/morning_pregen.py
```

### 环境变量

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `BASE_URL` | `http://127.0.0.1:8000` | 目标服务器地址 |
| `AUTH_USERNAME` | 无 | HTTP Basic 认证用户名（可选，需和 `AUTH_PASSWORD` 一起设置） |
| `AUTH_PASSWORD` | 无 | HTTP Basic 认证密码（可选） |

退出码：全部成功或没有待处理项时为 `0`；只要有一项失败就是 `1`（方便
launchd/cron 的失败通知）。

---

### macOS：用 launchd 每天早上 06:00 自动运行

launchd 是 macOS 的定时任务机制（比 cron 更适合 Mac，因为它能处理系统
休眠/唤醒）。

1. 创建 plist 文件 `~/Library/LaunchAgents/com.biangbiangmian3000.morning-pregen.plist`：

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.biangbiangmian3000.morning-pregen</string>

    <key>ProgramArguments</key>
    <array>
        <string>/usr/bin/python3</string>
        <string>/Users/daniel/Documents/biangbiangmian3000/scripts/morning_pregen.py</string>
    </array>

    <key>EnvironmentVariables</key>
    <dict>
        <key>BASE_URL</key>
        <string>http://127.0.0.1:8000</string>
    </dict>

    <key>StartCalendarInterval</key>
    <dict>
        <key>Hour</key>
        <integer>6</integer>
        <key>Minute</key>
        <integer>0</integer>
    </dict>

    <key>StandardOutPath</key>
    <string>/Users/daniel/Documents/biangbiangmian3000/data/morning-pregen.log</string>
    <key>StandardErrorPath</key>
    <string>/Users/daniel/Documents/biangbiangmian3000/data/morning-pregen.err.log</string>
</dict>
</plist>
```

（路径按实际用户名/项目路径调整；如果生产服务器加了认证，把
`AUTH_USERNAME`/`AUTH_PASSWORD` 也加进 `EnvironmentVariables`。）

2. 加载并启动：

```bash
launchctl load ~/Library/LaunchAgents/com.biangbiangmian3000.morning-pregen.plist
```

3. 常用管理命令：

```bash
# 立即手动触发一次（不用等到 06:00）
launchctl start com.biangbiangmian3000.morning-pregen

# 查看日志
tail -f ~/Documents/biangbiangmian3000/data/morning-pregen.log

# 卸载
launchctl unload ~/Library/LaunchAgents/com.biangbiangmian3000.morning-pregen.plist
```

---

### Linux 服务器：cron + systemd

服务器上假设 FastAPI 服务由 systemd 管理（见 issue #417 的部署文档），
cron 只负责在服务已经运行时定时触发预生成：

```cron
# 每天 06:00 运行早晨预生成脚本（假设服务已由 systemd 常驻运行）
0 6 * * * cd /opt/biangbiangmian3000 && /usr/bin/python3 scripts/morning_pregen.py >> data/morning-pregen.log 2>&1
```

用 `crontab -e` 添加以上一行。如果服务地址/端口非默认，加上环境变量：

```cron
0 6 * * * cd /opt/biangbiangmian3000 && BASE_URL=http://127.0.0.1:8000 /usr/bin/python3 scripts/morning_pregen.py >> data/morning-pregen.log 2>&1
```

---

## 多用户运维脚本（#1748）

在**仓库根目录**、以服务用户、用虚拟环境的 Python 运行：

```bash
sudo -u biang .venv/bin/python scripts/<脚本>.py …
```

完整的上线、备份、还原、回滚流程见 `docs/multi-user-release/OPERATIONS.md`。

### adopt_owner.py（T50）：把现有单用户库收编为 owner 账号

原地收编 `data/srs.db`，不移动、不改写任何学习数据：预检 → 一致性备份 → 指纹 → 在 `accounts.db` 建 owner 账号 → 加法式迁移 → 对照指纹校验。每一步可重复，中断后直接重跑。默认是演练（什么都不改）。

```bash
python3 scripts/adopt_owner.py --username NAME            # 演练
python3 scripts/adopt_owner.py --username NAME --apply    # 真正执行（先停应用）
```

选项：`--db`（默认 `data/srs.db`）、`--accounts-db`（默认 `data/accounts.db`）、`--backup-dir`（默认 `data/backups`）、`--display-name`。密码用 getpass 交互输入，或环境变量 `BBM_OWNER_PASSWORD`，**不接受命令行参数**。退出码 0 仅当全部检查通过。

### backup_all.py（T80）：整套备份

把整个多用户安装当作**一套**备份：`<备份目录>/set_<柏林时间>/`，含 `accounts.db`、每个账号的 `srs.db` 与媒体文件、`manifest.json`（大小、sha256、完整性、各表行数），最后写 `COMPLETE` 标记（没有它的备份会被还原脚本拒绝）。用 SQLite 在线备份 API，应用运行时可跑。

```bash
python3 scripts/backup_all.py --data-dir data --backup-dir data/backups [--compress]
python3 scripts/backup_all.py --verify data/backups/set_<时间>      # 只校验
```

选项：`--data-dir`（默认 `data`）、`--backup-dir`（默认 `<data-dir>/backups`）、`--accounts-db`、`--base-dir`（解析 `accounts.db` 里的相对路径，默认仓库根目录）、`--compress`（有 zstd 时压缩数据库）、`--verify SET_DIR`。退出码 0 仅当备份写完**并**校验通过。

### restore_set.py（T80）：整套还原

把备份还原到一个**空目录**：校验备份（COMPLETE、清单、大小、sha256、完整性、行数）→ 写出生产布局 → 逐文件复核 → 在临时副本上做功能检查。默认演练。

```bash
python3 scripts/restore_set.py <set_dir> --target <空目录>            # 演练
python3 scripts/restore_set.py <set_dir> --target <空目录> --apply
```

选项：`--i-know-this-is-live`（允许把线上 data 目录当目标，它必须仍是空的：先停应用并把旧目录移开）、`--live-data-dir`、`--base-dir`。备份集本身从不被修改。退出码 0 仅当全部通过。

### accounts.py（T31）：命令行账号管理

用 `python -m scripts.accounts`（在仓库根目录）。控制数据库是 `ACCOUNTS_DB`（默认 `data/accounts.db`），链接前缀取环境变量 `PUBLIC_BASE_URL`（也读 `.env`）。令牌只打印一次，不以明文保存。

```bash
python -m scripts.accounts create-owner --username NAME [--apply]   # 参数转交 adopt_owner.py
python -m scripts.accounts invite [--note 文字]                    # 生成邀请链接
python -m scripts.accounts recovery USERNAME                        # 生成找回密码链接
python -m scripts.accounts list                                     # 列出账号
python -m scripts.accounts disable USERNAME                         # 停用账号并结束其会话
python -m scripts.accounts enable USERNAME
```

另有全局选项 `--accounts-db`。

---

## backup_db.sh + backup_retention.py（issue #1279）

服务器数据库每 6 小时一份快照，cron 行由 `deploy/install_cron.sh` 从 `deploy/crontab.managed` 安装（不要手工 `crontab -e`）。

- `backup_db.sh`：`sqlite3 .backup` → `quick_check` → `zstd` 压缩 → 调用保留规则。环境变量 `BACKUP_DB` / `BACKUP_DIR` / `BACKUP_PYTHON` 只给测试用
- `backup_retention.py`：纯标准库。**默认 dry-run**，`--apply` 才删，`--compress` 把保留下来的未压缩 `.db` 压成 `.db.zst`
  - 2 天内全留；14 天内每天最新一份；60 天内每 ISO 周最新一份；更早的每个日历月永久保留最新一份；最新一份永远保留
  - 只认 `srs_YYYY-MM-DD_HH-MM-SS.db[.zst|.gz]`，其它文件（一次性手工备份）不碰

```bash
python3 scripts/backup_retention.py --dir data/backups            # 看计划
python3 scripts/backup_retention.py --dir data/backups --apply --compress
```

测试：`pytest tests/test_backup_retention.py`
