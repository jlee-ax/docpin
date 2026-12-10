# 0.1.44 安装与回滚测试

<p align="center"><a href="../../README.zh-CN.md">DocPin</a> · <a href="installation.md" lang="en">English</a> · <a href="installation.ko.md" lang="ko">한국어</a> · <strong>简体中文</strong> · <a href="installation.ja.md" lang="ja">日本語</a></p>

测试 ZIP 与从 v0.1.44 发布页下载的 ZIP 具有相同的 SHA-256：`d508794ef444b9c40214ac1c91fb1b5ed3a51ebe789321c98fed4d4c44273521`。以下结果均来自该包。[发布版本](https://github.com/jlee-ax/docpin/releases/tag/v0.1.44) · [发布工作流](https://github.com/jlee-ax/docpin/actions/runs/48295603263)

| 环境 | 实际结果 |
| --- | --- |
| Apple 芯片 Mac，未安装 Docker | 同意后 Docker 启动，解析与搜索服务就绪，DocPin 打开。 |
| Windows x64 虚拟机，未安装 Docker，WSL 2 已就绪 | 标准用户发起安装并进入应用。 |
| Windows x64 虚拟机，启用虚拟化需要重启 | 此前两次管理员认证失败。获准的运行中，重启后同一标准用户登录，安装自动恢复一次，无需第二条安装命令或再次同意安装。 |
| 两平台从 0.1.43 更新 | 人为占用端口，使 0.1.44 无法启动。两端均回滚至 0.1.43，释放端口后可重新打开原测试 PDF、批注与回答。 |

更新检查覆盖安装路径、端口、研究数据和设置。账户配置的保留情况使用合成设置验证。安装测试期间未调用模型。[结果与源记录摘要](records/install-receipts.json)
