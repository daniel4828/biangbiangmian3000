# 浏览器本地缓存（#1826）

> 目标：重复访问更快，同时不冒数据错误的风险。原则：**只缓存"内容永远不会变"或"先显示旧的、马上刷新"的东西**。

## 缓存了什么、放在哪

| 内容 | 位置 | 策略 |
|------|------|------|
| `/static/...?v=<hash>`（JS/CSS/图片） | Service Worker，Cache Storage `bbm-static-v1` | cache-first。URL 里的 hash 是文件内容，所以命中即正确；写入新 hash 时删掉同一路径的旧 hash |
| `/api/tts-file`（mp3，内容寻址） | Service Worker，Cache Storage `bbm-audio-v1` | cache-first，最多 3000 条（超出按插入顺序删最旧的，异步进行） |
| Words 列表（`browseWords:<lang>`） | IndexedDB `bbm-cache` / `kv`（`static/js/local-cache.js`） | 先显示存下的列表，再后台全量刷新；刷新完成后覆盖存档 |
| 首页牌组列表 | localStorage（#1821，`home.js` 的 `_saveHomeCache`） | stale-while-revalidate，`home-stale` 把数字和牌组名称（#1880）调暗 |
| Progress 统计 `statsCache` | localStorage | 同上；`#view-stats.stats-stale` 调暗，刷新成功后换新并重写 |

Service Worker 脚本是 `static/sw.js`，由 `GET /sw.js`（根路径，作用域覆盖整个应用；`Cache-Control: no-cache`）提供，`boot.js` 在账号检查之后注册（fire-and-forget，失败只警告）。`navigator.storage.persist()` 请求持久存储，避免浏览器在空间紧张时清掉缓存。

## 故意不缓存

- **复习队列 `/api/today*`、评分接口、其余 `/api/*`**：旧队列会让已复习的卡片再次出现、造成重复评分。
- **HTML 页面**（`/`、`/add`、`/dict`、`/login` …）：始终走网络，部署后下一次打开就拿到新的 hash 引用；已经打开着的页面见下面「自动加载新版本」。
- Service Worker **只存 `ok`、状态 200、非重定向（`redirected` 为假）的响应**（静态文件还要求 `type === 'basic'`，音频要求 `Content-Type: audio/*`）。所以 401、303 登录跳转、404/429/503 永远不会被缓存，也不会被缓存响应顶替。

## 自动加载新版本（#1984）

部署后，一直开着的页面（iOS 主屏幕应用、Mac 的 WKWebView、Android 的 WebView）会自己刷新，不用手动重启。代码在 `static/auto-update.js`，用于 `/`、`/add`、`/dict`、`/quick`。

- **版本号**：`static_assets.py` 在每个页面里插入 `<meta name="app-version">`（页面内容的 hash，任何静态文件变了它就变）。
- **等服务器重启完**：`deploy.sh` 先拉文件、后重启。响应头 `X-App-Ready: 0` 表示页面和进程启动时的不一样（马上要重启），客户端继续等。
- **什么时候检查**：页面回到前台时，以及每 5 分钟一次。刷新前总是重新请求一次确认。
- **什么时候刷新**：只在安全的时候（刚回到前台还没操作，或 10 秒没有操作）。每个页面用 `window.autoUpdatePage.ready()` 自己判断。主应用：没有未保存的评分、后台任务、正在播放的音频、输入的文字、弹窗；只在牌组列表刷新，复习界面只在离开 10 分钟以上时刷新（刷新后回到卡片）。`/quick` 只在隐藏时刷新，并用 sessionStorage 恢复对话和草稿。
- **防死循环**：同一个版本只尝试刷新一次（sessionStorage `autoUpdateTried`）。

## 换账号 / 注销

`account.js` 的 `clearAccountBrowserState()` 清掉非设备 localStorage、sessionStorage、**全部 Cache Storage**（含 SW 的两个缓存）和 IndexedDB（`localCacheClear()` 删除整个 `bbm-cache` 库；任何一项失败都会进入返回的 `failed` 列表）。

## Safari / 音频 Range 请求

`<audio>` 元素会发 `Range: bytes=…` 请求，Safari/iOS 要求回答 206。缓存条目以**不带 Range 的 URL** 为键存整个文件；收到 Range 请求时 SW 从完整正文切片，回 206（`Content-Range`、`Content-Length`、`Accept-Ranges: bytes`），范围非法回 416。缓存未命中时 SW 用不带 Range 的请求取整个文件再存、再切片。

## 升级缓存格式

改缓存结构时把名字里的版本号加一（`bbm-static-v2`…）；`activate` 会删除所有不是当前名字的 `bbm-*` 缓存。
