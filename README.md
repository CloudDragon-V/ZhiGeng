<div align="center">
  <img src="assets/zhigeng.png" width="72" alt="知更简报图标">
  <h1>知更简报 · ZhiGeng</h1>
  <p>每天两份，读完就合上。</p>
  <p>
    <strong><a href="https://github.com/CloudDragon-V/ZhiGeng/releases/download/v0.41.1/ZhiGeng-0.41.1-Windows-x64.zip">下载 Windows 便携版 · 0.41.1</a></strong>
    　·　
    <strong><a href="https://github.com/CloudDragon-V/ZhiGeng/releases/download/v0.41.1/ZhiGeng-Android-1.26.0.apk">下载 Android 安装包 · 1.26.0</a></strong>
  </p>
  <p><a href="https://github.com/CloudDragon-V/ZhiGeng/releases/latest">发布说明</a>　·　<a href="https://github.com/CloudDragon-V/ZhiGeng/releases/download/v0.41.1/SHA256SUMS.txt">SHA-256 校验值</a>　·　<a href="LICENSE">MIT</a></p>
</div>

知更简报把公开订阅源、B 站热门视频简介和 GitHub 近期高星项目汇成个人早晚报。你可以自己选来源、定时间、写阅读偏好。每次获取以 10 条为目标，生成一条就能先读一条。

## 下载后怎么用

- **Windows x64**　完整解压 ZIP，打开 `ZhiGeng` 文件夹，双击 `ZhiGeng.exe`。无需安装 Python，请保留旁边的 `_internal` 文件夹。
- **Android 8.0 及以上**　在手机上打开 APK，按系统提示安装。从旧版升级时，未收藏的旧简报会暂时隐藏，可在「偏好」中点「恢复已清空简报」。
- **首次阅读**　点「获取 10 条」即可联网更新，不填 API 密钥也能读来源原文。Windows 版默认随登录启动，关闭窗口会留在托盘，可在「偏好与推送」中调整。

想自己构建？查看 [Windows 源码运行说明](#windows-快速开始)、[Android 构建说明](android/README.md) 或 [源码导览](#源码导览)。

![知更简报 Windows 书桌主题，五篇文章在同一屏展示](docs/preview.png)

*Windows 书桌主题。图中的文章、评分和互动数据均为离线演示。*

## 怎样读一份简报

- **获取和刷新分开。** “获取 10 条”联网找新内容。“刷新”只给已有简报换个顺序。点“阅读全文”在当前位置展开，收起时回到原来的位置。
- **短文直接读，长文先看摘要。** 程序先清理作者推广、网页导航和文末资料清单。清理后不超过 1,000 个非空白字符，直接显示原文。启用 AI 后，中文长文可在简报与原文之间切换，英文原文在上、译文在下。
- **分清两种影响。** “现实影响”看事件会怎样改变你的日程、开销或机会。“阅读影响”看读完后判断、行动和注意力会怎样变化。两项各 0–5 分，点开可读理由。高分也可能代表分心，分数不改变排序。
- **把讨论留在评论区。** 启用 AI 后，每篇整理完成的稿件带 5 条不同角度的评论。抓到的公开评论保留来源。还可以打开阅读秘书，围绕文章提问、修改偏好或生成专题简报。

## Windows 快速开始

在 Windows x64 上准备 Git 和 Python 3.14。在 PowerShell 中运行以下命令。

```powershell
git clone https://github.com/CloudDragon-V/ZhiGeng.git
Set-Location ZhiGeng
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

首次正常启动会按本机设置启用托盘、登录启动和定时任务。默认在北京时间 08:00 和 20:00 更新，错过时段后启动可能触发当期抓取。可在“偏好与推送”里调整。Windows 同一时段只自动尝试一次，失败后可手动获取。关闭窗口默认留在托盘，右键托盘图标可以完全退出。

只想先试界面，可以把最后一行换成下面的离线命令。它使用独立数据目录，关闭自动抓取和模型调用。

```powershell
.\.venv\Scripts\python.exe app.py --offline --data-dir .\artifacts\demo
```

### 模型和数据

不填密钥也能阅读公开来源。在“AI 设置”中选择 OpenAI 或 DeepSeek，保存自己的 API 密钥，读取模型列表后选择账号可用的模型。文章整理、翻译、影响评分和对话会把相关内容、偏好或上下文发送到所选服务，可能产生调用费用。

Windows 将阅读记录保存在 `%LOCALAPPDATA%\ZhiGeng`，密钥由 Windows 凭据管理器保存。Android 使用系统 Keystore 保护本地密钥。两个客户端各自保存数据。分享问题时请去除个人阅读内容和密钥。

### 测试与打包

```powershell
.\.venv\Scripts\python.exe tools\test_desktop.py
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\build.ps1
.\.venv\Scripts\python.exe verify_package.py
```

第一行运行 Windows 离线回归测试。构建后从 `dist\ZhiGeng\ZhiGeng.exe` 启动，移动时保留整个文件夹。验证脚本在独立目录检查阅读界面和托盘唤醒，并把便携压缩包写到 `releases/` 下。Android 8.0 及以上版本的构建、签名与测试参见 [Android 说明](android/README.md)。

## 源码导览

| 想了解的功能 | 从这里开始 |
| --- | --- |
| Windows 主窗口和托盘 | [app.py](app.py) · [ui.py](zhigeng/ui.py) · [desktop_instance.py](zhigeng/desktop_instance.py) |
| 来源、去重与早晚报 | [来源目录](assets/public_sources.json) · [sources.py](zhigeng/sources.py) · [engine.py](zhigeng/engine.py) |
| 正文清理和长短文规则 | [material_cleaning.py](zhigeng/material_cleaning.py) · [reading_policy.py](zhigeng/reading_policy.py) |
| 模型请求、提示词与影响评分 | [ai.py](zhigeng/ai.py) · [impact.py](zhigeng/impact.py) |
| 阅读秘书与偏好操作 | [assistant_service.py](zhigeng/assistant_service.py) · [assistant_actions.py](zhigeng/assistant_actions.py) |
| Android 本地界面和后台任务 | [WebView 资源](android/assets) · [Java 源码](android/src/cn/zhigeng/brief) |

## 许可

项目原创代码使用 [MIT 许可证](LICENSE)。随仓库提供的[霞鹜文楷 GB 屏幕阅读版](assets/fonts/SOURCE.txt)按 [SIL Open Font License 1.1](assets/fonts/LXGWWenKai-OFL.txt) 分发。第三方库各自沿用其许可证。订阅目录只提供来源信息，文章与评论的权利归各自权利人。
