# 知更简报 Android

Android 8.0（API 26）及以上。Java 负责抓取、存储和定时任务，WebView 加载本地阅读界面。应用可直接阅读公开来源。需要摘要、翻译和 AI 评论时，在“AI 设置”中填写自己的密钥并选择可用模型。

## 在 Windows 上构建

准备 PowerShell、JDK 17 或更高版本、Android SDK Platform 35 和稳定版 Build Tools（本项目使用 36.0.0）。设置 `JAVA_HOME` 和 `ANDROID_SDK_ROOT`，也可以用 `ANDROID_HOME` 指定 SDK。当前脚本直接调用 Android 构建工具，无需 Gradle。

在仓库根目录运行以下命令。

```powershell
.\android\build.ps1
```

也可以显式指定路径。

```powershell
.\android\build.ps1 -JavaHome 'E:\JDK' -SdkRoot 'E:\Android\Sdk'
```

产物位于 `android/build/`。脚本会检查 APK 的签名、对齐和必需资源，将结果写入 `android/verification/`。构建会读取仓库根目录下的 `assets/reading_sources.json` 和 `assets/fonts/`，请保留完整目录结构。如果资源工具无法处理临时路径里的中文字符，可把当前 PowerShell 会话的 `TEMP` 和 `TMP` 设为可写的纯英文目录。

首次构建会在 `android/.private/` 生成专属签名文件与密码。**请离线备份整个目录，不要上传或分享。** 后续覆盖安装须沿用同一签名。自己构建的 APK 无法直接覆盖其他签名的安装包。

## 测试

加上 `-Tests` 同时构建独立的测试 APK。若还提供本机的 `org.json:json:20250517` JAR，脚本会在桌面 JVM 上执行阅读流程测试，使用模拟模型回复。

```powershell
.\android\build.ps1 -Tests -JsonJar 'E:\deps\json-20250517.jar'
```

安装 Node.js 20 以上版本和 Python 3 后，可以单独运行界面检查及两端共用的评论用例。

```powershell
node .\android\tests\reader-wheel.test.js
node .\android\tests\reading-layout.test.js
node .\android\tests\reading-original.test.js
python .\android\tests\test_appraisal_style.py
```

这些测试无需联网。真机上的通知调度取决于系统授权和电池管理设置。
