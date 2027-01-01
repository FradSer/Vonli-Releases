# Vonli for Mac

按住右 Option 说话，松开后，Vonli 会把语音转成文字。你可以保留原文，也可以开启自动整理，再把结果填回正在使用的 App。

**[下载 Mac 版](https://github.com/FradSer/Vonli-Releases/releases/download/v0.2.0-23/Vonli-0.2.0-23-arm64.dmg)** · [0.2.0 (Build 23)](https://github.com/FradSer/Vonli-Releases/releases/latest) · [SHA-256](https://github.com/FradSer/Vonli-Releases/releases/download/v0.2.0-23/Vonli-0.2.0-23-arm64.dmg.sha256) · [验证标签签名](https://github.com/FradSer/Vonli-Releases/tags) · [官网](https://vonli.frad.me/) · [隐私与音频](https://vonli.frad.me/privacy)

适用于搭载 Apple 芯片、运行 macOS 26 或更高版本的 Mac。安装包已使用 Developer ID 签名并通过 Apple 公证。下载无需登录 GitHub。

## 开始使用

1. 打开 `.dmg`，将 Vonli 拖入「应用程序」，再从那里打开。
2. 在「设置 → 在线服务」中选择转写服务，填入自己的 API 密钥。选择「仅转写」可跳过文字整理。
3. 允许使用麦克风即可在窗口录音并复制结果。在「设置 → 权限」中可分别配置全局快捷键和自动填入。macOS 27.3 或更高版本可选择要授权的目标 App。

使用自备 API 时，Vonli 免费。录音直接发给你选择的转写服务。启用文字整理后，转写结果会发给所选整理服务。服务商可能按用量收费。

## 反馈问题

先[搜索已有问题](https://github.com/FradSer/Vonli-Releases/issues)，也可以[报告故障或提出建议](https://github.com/FradSer/Vonli-Releases/issues/new/choose)。公开提交需要登录 GitHub。请使用虚构示例，移除密钥、私人录音、转写内容和截图中的个人信息。需要私下沟通时，请联系 [hey@frad.me](mailto:hey@frad.me)。

## Downloads and support

[Verify the release tag signature](https://github.com/FradSer/Vonli-Releases/tags).

Vonli turns speech into editable text on Apple silicon Macs running macOS 26 or later. [Download the signed and notarized DMG](https://github.com/FradSer/Vonli-Releases/releases/download/v0.2.0-23/Vonli-0.2.0-23-arm64.dmg), drag Vonli to Applications, and connect your speech provider. Vonli is free with your own API access. Your provider may charge for usage.

[Report a bug or request a feature](https://github.com/FradSer/Vonli-Releases/issues/new/choose) in Chinese or English. Issues are public. Use fictional examples and omit keys, private audio and transcripts.

Choose the `.dmg` under **Assets** to install Vonli. The macOS app source stays private.

## Website

[官网静态文件](website/) 包含首页、听写演示和隐私页。新版通过验证后，下载链接、版本号、文件大小和 SHA-256 会一起更新。

[View the live site](https://vonli.frad.me/) or [browse the static files](website/). To preview the site locally, run `python3 -m http.server 8000 --bind 127.0.0.1 --directory website` from the repository root and open [localhost](http://127.0.0.1:8000/). The demo uses sample text and never records audio.
