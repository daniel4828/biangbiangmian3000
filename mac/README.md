# Biangbiang（Mac 应用）

菜单栏里有词典悬浮面板（服务器的 `/quick` 页面）、划词翻译和截图 OCR（翻译窗口是 `/translate` 页面，打包在应用里：改了它要重新安装）。原生部分只是外壳：新功能先做在网页和服务端，不在 Swift 里重写复习逻辑（#1947）。

## 安装和更新

```bash
bash mac/install.sh
```

编译、安装到 `/Applications/Biangbiang.app`、签名并启动；旧的「Biangbiang Quick」会被替换，设置和登录保留（包名没变）。钥匙串里有「Apple Development」或「Developer ID Application」证书时用它签名，系统权限在更新后保留；否则用 ad-hoc 签名，脚本会重置权限，每次更新后要重新授权。

## 主窗口

默认关闭（Daniel 2026-12-28：改回用网页版）：应用只在菜单栏里，「Biangbiang öffnen」和提醒打开已安装的网页应用（例如 Vivaldi 里的；没有安装时用浏览器）。菜单「Eigenes Hauptfenster」可以重新打开主窗口，以下内容只在打开时适用。

- 关掉窗口（⌘W）后应用留在菜单栏，Dock 图标消失；⌘Q 才完全退出。开机自启时不打开窗口。
- 标题栏颜色跟随网页主题。不要设 `window.appearance`：会让网页的「System」主题失效。
- ⌘ 快捷键先给网页，网页不处理才轮到菜单。菜单项通过 `MainWindowController.run()` 调用网页的全局函数（`openBrowse()` 等，见 `MainMenu.swift`），改函数名时要一起改。
- 服务器不可达或返回 5xx 时显示错误页，每 10 秒自动重试。
- 每 15 分钟、应用失去焦点和唤醒后查询 `/api/review/due-status`：到期数显示在菜单栏和 Dock，提醒规则与 Android 相同（`Sources/BiangKit/Reminder.swift`，见 `docs/architecture/android.md`）。两者都能在菜单里关掉。

| 快捷键 | 功能 |
|--------|------|
| ⌘1 – ⌘5 | 首页、单词、统计、存档、Ask |
| ⌘N / ⌘I | 加词 / 导入 |
| ⌘K / ⌘B | 搜索 / 侧边菜单 |
| ⌘, | 设置 |
| ⌘+ / ⌘- / ⌘0 | 缩放 |
| ⌘R | 重新加载 |

## 测试

`swift test --package-path mac`（需要 Xcode）。手动启动的 `.github/workflows/mac.yml` 另外用 `Vorschau/demo.yaml` 的虚构卡片启动应用并截图。手动试：`mac/.build/biangbiang-quick -mainWindow YES -serverURL http://127.0.0.1:8000 -startScript "openStats()"`。

## 全局快捷键

| 快捷键 | 功能 |
|--------|------|
| ⌥⇧K | 显示/隐藏词典面板 |
| ⌥⇧D | 翻译选中的文字 |
| ⌥⇧S | 框选屏幕区域，识别文字并翻译（译文自动复制） |
| ⌥⇧O | 框选屏幕区域，只把识别出的文字复制到剪贴板 |

菜单里也有对应的项目，外加「Übersetzer öffnen」（重新显示上次的内容）。如果菜单里出现「⚠ … belegt」，说明该快捷键被别的程序占用了。

## 权限（系统设置 → 隐私与安全性）

- **辅助功能**：划词翻译（⌥⇧D 和选中文字旁的小图标）。没授权时菜单里有一项可点开系统提示。
- **屏幕录制**：截图 OCR（⌥⇧S、⌥⇧O）。授权后应用可能需要重启。

应用读不到选中文字时，会模拟 ⌘C 读取，之后恢复原来的剪贴板。

## 设置

- 菜单「Übersetzung…」：目标语言（默认德语）、原文已是目标语言时改译成什么（默认中文）、是否在选中文字旁显示图标、是否用 macOS 的离线翻译（默认开）。图标旁的 T / T+1（默认开）一点就把选中的词加到今天 / 明天，可在同一处用「Dort auch T und T+1 zeigen」关掉。
- 离线翻译要先下载语言：系统设置 → 通用 → 语言与地区 → 翻译语言…。还缺语言时菜单里有「Sprachen für schnelles Übersetzen laden…」。
- 只需登录一次（登录 Cookie 会保存，重启后仍有效，所有窗口共用）。
- 词典面板：Esc 或点击别处会隐藏。翻译窗口：Esc、关闭按钮或点击别的应用时隐藏（#1936）；位置和大小会记住。
- 其他菜单项：开机自启、修改服务器地址、重新加载、退出。
- 服务器地址默认 `https://biangbiangmian3000.danielschreiber.eu`，可在菜单「Server-Adresse…」修改（本地开发可填 `http://localhost:8000`）。

## 命令行 OCR

```bash
mac/.build/biangbiang-quick --ocr 图片.png
```
