# Biang Android

网页版的 WebView 外壳。需要 JDK 17 与 Android SDK。

```bash
./gradlew assembleDebug
adb install app/build/outputs/apk/debug/app-debug.apk
```

设计、签名与发布见 `../docs/architecture/android.md`。
