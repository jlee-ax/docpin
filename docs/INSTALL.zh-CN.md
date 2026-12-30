# 安装 DocPin

<p align="center"><a href="../README.zh-CN.md">DocPin</a> · <a href="INSTALL.md" lang="en">English</a> · <a href="INSTALL.ko.md" lang="ko">한국어</a> · <strong>简体中文</strong> · <a href="INSTALL.ja.md" lang="ja">日本語</a></p>

在 Codex 中注册插件后，只需提出一次安装请求。DocPin 会准备专用的 Python、Node、Pi 运行时和本地应用。应用打开后，再连接模型账户。

## 开始前的准备

| 项目 | 要求 |
| --- | --- |
| 电脑 | 搭载 Apple 芯片的 Mac，或 x64 Windows 电脑 |
| Codex | 支持插件的桌面版，以当前操作系统用户身份登录 |
| Docker | 可复用本机 Linux 容器引擎；若未安装，DocPin 会询问是否安装 Docker Desktop。Windows 使用 WSL 2。 |
| 资源 | 建议内存 16 GiB，Docker 可用约 8 GiB。建议在安装 Docker 后预留 10 GiB 磁盘空间，研究数据另计。 |
| 模型账户 | 有权使用相应模型的 OpenAI 账户。DocPin 中的授权与 Codex 登录相互独立。 |

首次安装会从 GitHub、官方运行时下载站、npm 和容器镜像仓库获取文件。使用时还需连接模型提供商和请求的文献网站。模型额度不包含在内，适用提供商的账户条件与用量限制。此版本不支持 Intel Mac、Windows ARM、远程 Docker 或多用户及公网服务器部署。处理机密文档前请阅读[数据流向与隐私](../PRIVACY.zh-CN.md)。

## 1. 注册插件并安装

**已安装的用户**请按[稳定通道迁移说明](MANAGEMENT.zh-CN.md)操作，无需重复注册新标签。以下命令供首次安装使用。

使用 Codex CLI 注册 DocPin [v0.1.50](https://github.com/jlee-ax/docpin/releases/tag/v0.1.50)。

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.50
codex plugin add docpin@docpin
```

在 Windows 上，请使用默认安装目录或选择路径较短的文件夹。

请 Codex 运行 DocPin 安装。在 Mac 上按对话提示继续；在 Windows 上用文件资源管理器打开 Codex 指定的文件夹，双击 **DocPin Setup.cmd**。已安装但未启动的 Docker Desktop 会自动启动；若未安装，DocPin 会先征得同意，再启动经过签名的官方安装程序。请按提示审阅 Docker 的协议并完成系统授权。Windows 若需重启以启用 WSL 2，请重新登录原账户，已批准的安装会自动继续。无需另装 Ubuntu 等 Linux 发行版。

本地引擎和 Compose 就绪后，安装程序下载指定版本的文档解析和搜索镜像。服务就绪且应用响应后，DocPin 会显示所用安装位置，并打开经验证的本地地址。默认地址为 `http://127.0.0.1:8765`；自定义端口时请使用实际返回的地址。

## 已有 DocPin 或 DocPin Local 测试版

安装程序先核对已保存的安装 ID 和位置。不要同时发起两次安装。测试版 DocPin Local 与正式插件来源独立；替换时只移除旧的 Codex 插件条目，保留应用和研究文件夹。若找到多个安装，请选择要继续使用的位置。[管理与数据保留](MANAGEMENT.zh-CN.md)

## 2. 连接模型账户

出现登录提示时，在 OpenAI 官方页面完成 Pi 授权。Codex 登录不会自动完成这一步。请勿把密码或令牌粘贴到对话中；默认安装无需提供商 API 密钥。新安装默认使用浅色主题和 GPT-6 Luna，更新会保留偏好设置。如果账户无法使用当前模型，请在 **Model settings** 中选择可用模型并测试连接。应用不会擅自替换模型。设置加载后应显示模型名；若只显示 Model settings，请检查其中的连接状态。

## 3. 打开第一篇论文

粘贴 PDF 链接或上传 PDF。HTML 页面不能作为当前文档。解析期间可先用 Quick，例如请它找到描述主要实验的段落。Evidence 就绪后，可问“结果说明什么，依赖哪些假设？” 将指针移至引文可预览，点击可跳转到原文。PDF 与对话并排显示，含引文的 Evidence 回答提供原文入口。History 要待经过复核的知识加入图谱后才可使用。

## 安装暂停时

按当前安装的 Docker 提示继续；如需重启，请以原账户登录。Windows 按用户卸载 Docker 后若仍提示安装不完整，请检查卸载程序留下的文件；DocPin 不会删除不明文件。端口占用时请选择空闲端口，目标目录有无关文件时另选目录，不要终止其他进程或覆盖文件。若只注册了插件，仍需运行其 setup 才能打开应用。DocPin 不会暗中更新共用 Docker 或停止其他应用的容器。[故障排查](TROUBLESHOOTING.zh-CN.md)

## 版本、位置与端口

随版本指定的基线为 Python 3.14.10、Node 24.22.2、Pi 0.87.1。已获批准的兼容 Pi 0.87.x 可保留。专用运行时位于所选应用目录旁。macOS 默认目录为 `~/Library/Application Support/DocPin`，Windows 为 `%LOCALAPPDATA%\DocPin`。应用、解析器和搜索端口默认为 8765、5001、8888。安装程序会记录所选位置与端口。位置缺失或存在多份安装时请明确选择，不会自动新建。

### 排障时手动调用安装入口

将占位符替换为已安装插件 setup 实际记录的路径，不要猜测缓存版本。PowerShell 的执行策略仅对该进程生效。

```sh
# macOS
/bin/sh "<PLUGIN_ROOT>/docpin.sh" setup
```

```powershell
# Windows
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "<PLUGIN_ROOT>\docpin.ps1" -Action setup
```

### 校验手动下载的 ZIP

请从发行版的 **Assets** 下载 [docpin-0.1.50.zip](https://github.com/jlee-ax/docpin/releases/download/v0.1.50/docpin-0.1.50.zip)，而非源码压缩包。运行适用于当前系统的命令，将输出与 [v0.1.50 的官方 SHA-256](https://github.com/jlee-ax/docpin/blob/v0.1.50/docs/INSTALL.zh-CN.md?plain=1#L74) 或下方的校验文件进行比对。

[校验文件](https://github.com/jlee-ax/docpin/releases/download/v0.1.50/docpin-0.1.50.zip.sha256) · [文件清单](https://github.com/jlee-ax/docpin/blob/v0.1.50/release-inventory.json) · [DocPin Source-Available License 1.1](https://github.com/jlee-ax/docpin/blob/v0.1.50/LICENSE)

```sh
# macOS
shasum -a 256 docpin-0.1.50.zip
```

```powershell
# Windows
Get-FileHash .\docpin-0.1.50.zip -Algorithm SHA256
```

若校验值不一致，请勿安装。校验值用于验证文件完整性，不代表发布者签名。[更新、停止、卸载或重新安装](MANAGEMENT.zh-CN.md)；删除应用代码不会清除研究数据。

<details>
<summary>开发者专用 · 核对本地构建</summary>

以下 SHA-256 仅适用于从此处的源码运行 `tools/build_release.py` 构建的 ZIP。请使用上方的官方校验值验证 GitHub 发行版。

`81244d2d951d060a6cc755703668cbd65a55c7fd70e6b56e6ac100018fb5d3f6`

</details>
