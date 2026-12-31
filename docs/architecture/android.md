# Android 外壳应用（#1917）

与 `ios/Biang/` 对应：整个应用就是网页版，原生部分只做浏览器做不到的事。保持精简：不用 Compose、不用架构框架，功能尽量做在网页和服务端。

## 结构（`android/app/src/main/java/eu/danielschreiber/biang/`）

| 文件 | 职责 |
|------|------|
| `MainActivity.kt` | WebView、下拉刷新、错误面板、链接分流、JS 对话框、文件选择、返回键、系统栏颜色 |
| `PageScript.kt` | 页面加载完成后注入的脚本（下拉守卫、系统栏颜色、播放状态） |
| `NativeBridge.kt` | `window.BiangNative`：`setPull` / `setBars` / `setPlaying` |
| `PlaybackService.kt` | 后台播放的前台服务 |
| `ReminderJob.kt` | 定时轮询服务器 |
| `Reminder.kt` | 提醒判定（纯 Kotlin，有单元测试） |
| `DueAlarm.kt` / `DueApi.kt` | 最后一张卡到期的闹钟；查询 `due-status` |
| `Notifications.kt` | 通知渠道与发送 |
| `Links.kt` | 链接分类（纯 Kotlin，有单元测试） |
| `LookupActivity.kt` | 选词查词的底部小窗口（加载 `/translate?popup=1`） |
| `Lookup.kt` | 选中文字的清理与查词网址（纯 Kotlin，有单元测试） |
| `AppConfig.kt` | 服务器地址 |

## 行为与原因

- **下拉刷新有守卫**：页面里有自己的滚动容器、固定浮层和输入框，在那上面向下滑是在滚动内容，不能变成整页刷新（复习中途刷新很恼人）。只有单指、触点不在这些元素上、页面在顶部时才允许。
- **系统栏颜色取自页面边缘**：状态栏用页面最上边的颜色，手势条区域用最下边的颜色，所以标签栏和复习按钮栏会一直延伸到屏幕底部。脚本只看页面背景和 `fixed`/`sticky` 元素，滚动的内容不影响颜色；半透明的层会叠加计算。
- **播放前台服务**：锁屏或切到别的应用后，系统可能冻结进程，故事朗读会中断。所以离开应用时若正在播放就起 `mediaPlayback` 服务；故事是逐句播放、句间有加载空隙，停止播放 20 秒后服务才退出。代码里绝不调用 `webView.onPause()` / `pauseTimers()`。
- **用 JobScheduler 轮询，而不是推送**：不依赖 Google 服务，以后换到 GrapheneOS 也能用，所以不用 Firebase。
- **约 15 分钟轮询一次**（系统允许的最短周期，省电模式下可能更晚）。应用在前台时不查。两条提醒规则，每条每个 Anki 日最多一次：
  1. 收尾卡全部到期（`ready`）：8–22 点（含 22 点整个小时）提醒。
  2. 否则还有未做的 new/review 卡（`other_due > 0`）：17–22 点提醒。
  没有任何到期卡时撤掉已显示的提醒。
- **最后一张卡到期时通知（精确闹钟，`DueAlarm.kt`）**：学习步骤只有几分钟，15 分钟轮询太粗。网页在结束页调用 `BiangNative.dueReminder(开关, 视图)`，应用离开前台时也会同步：取 `due-status` 的 `last_due_in_s` 定一个本地闹钟；闹钟响时再查一次（卡可能已在电脑上做完），正在复习时不通知。不依赖服务器推送。开关在网页设置 → Review → Notification（仅本设备，默认开）。通知渠道沿用 “Last cards of the day”。
- **通知渠道也是开关**：在系统设置里关掉 “Last cards of the day” 或 “Daily review reminder” 即可。
- **点通知打开应用**；打开应用时提醒自动消失。
- 通知权限（Android 13+）只在登录后的第一个页面问一次。
- 禁止备份（`allowBackup=false`）：登录 Cookie 不能进云备份。
- 5xx 时显示错误面板（部署时服务器会重启）；网络恢复后自动重试。
- **选词查词（#1955）**：在任意应用里选中文字，点选词菜单里的「Biangbiang」（`PROCESS_TEXT`），当前应用上方从底部弹出小窗口，可以直接加词。
  - **小窗口是翻译页，不是词典（#1969）**：Daniel 要的是 Google 翻译那种小窗口：词和译文马上出现，词下面是「Heute / Morgen」。AI 词典从窗口里的「Wörterbuch」打开，返回键回到译文。界面在 `static/translate.html` 的 `popup=1` 模式，说明见 `dictionary.md`。
  - 窗口高度跟着页面（`window.BiangSheet.fit(px)`，屏幕的 30 %–85 %）；登录页和词典页用 60 %。
  - 第三个入口是 `ACTION_TRANSLATE`：系统在选词菜单里自己放的「Translate」。装了 Google 翻译时，系统可能先问用哪个应用（未在真机上验证）。
  - **`PROCESS_TEXT` 项在别的应用的 WebView 里可能看不到**：Android 11 起，该应用要在 manifest 的 `<queries>` 里声明 `PROCESS_TEXT`。
  - 第二个入口是分享菜单（`SEND`）：有些应用用自带的选词菜单，不显示系统的 `PROCESS_TEXT` 项。Chrome 分享选中文字时附带的链接和引号会去掉。
  - 文字放在网址片段 `#q=…` 里，不放查询参数：选中的内容不进服务器访问日志。
  - `taskAffinity=""`：否则分享时会把 Biang 主窗口带到前面。
  - 未登录时小窗口显示登录页，登录成功跳到首页后自动回到查词。
  - 加词任务在服务端继续跑，关掉窗口也没事。
  - 小窗口里的错误面板只能手动重试。

## 服务端接口

`GET /api/review/due-status` → `{due_now, later_today, last_due_in_s, other_due, ready, day}`，任何登录成员可用，只读、不发邮件。应用带 WebView 的登录 Cookie 调用；401 表示已登出，跳过本次。邮件提醒（`/api/review/due-notify-check`）与它无关，照常工作。

## 构建

需要 JDK 17 和 Android SDK（API 36）。

```bash
cd android
./gradlew testDebugUnitTest lintDebug assembleDebug
./gradlew assembleRelease -PversionCode=2
```

debug 版包名带 `.debug` 后缀，可与正式版并存。CI：`.github/workflows/android.yml`（单元测试、lint、编译，再用模拟器启动一次应用：`android/smoke-test.sh`）。

## 签名与发布

- 发布密钥**不在仓库里**（仓库公开）。通过环境变量签名：`BIANG_KEYSTORE`（密钥库路径）、`BIANG_KEYSTORE_PASSWORD`（同时用作密钥密码）、`BIANG_KEY_ALIAS`。不设 `BIANG_KEYSTORE` 时 release APK 不签名、无法安装。
- **密钥丢失 = 必须卸载应用重装**（需要重新登录）。
- 发布标签：`android-v<versionCode>`。
- 发布流程：改动合并到 `main`（或手动触发 workflow `Android`）后，CI 用 Actions secrets `ANDROID_KEYSTORE_BASE64` / `ANDROID_KEYSTORE_PASSWORD` 签名，发布正式 Release（标签 `android-v<编号>`，编号 = 已有最大编号 + 1，因为 Mac 和 VPS 也会发布；文件 `biang.apk`）。没有 secrets 时只建一个未签名的**草稿**。secrets 只能由 Daniel 设置；云端代理既不能写 secrets，也不能上传 Release 文件。
- 密钥保存在 Daniel 的私有 Claude 项目文件 `biangbiangmian3000/android-signing/`。
- 安装：直接装 APK，或用 Obtainium 填仓库 URL，从 GitHub Releases 取 APK。

## 已知缺口

Android WebView 不支持语音识别，搜索的麦克风按钮只会聚焦输入框（用键盘听写代替）。
