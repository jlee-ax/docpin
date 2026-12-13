# 管理、更新与卸载

<p align="center"><a href="../README.zh-CN.md">DocPin</a> · <a href="MANAGEMENT.md" lang="en">English</a> · <a href="MANAGEMENT.ko.md" lang="ko">한국어</a> · <strong>简体中文</strong> · <a href="MANAGEMENT.ja.md" lang="ja">日本語</a></p>

请 Codex 使用 **DocPin manage** 执行所需操作，先检查现有安装。管理操作报错时，不要改用开发脚本或手动 Docker、npm 命令绕过。

| 请求 | 作用 |
| --- | --- |
| Status / doctor | 检查安装与兼容性，不向模型提问。 |
| Open DocPin | 以原端口启动或复用现有实例。 |
| Stop | 安全停止，除非明确授权取消，否则等待当前研究或账户操作完成。 |
| Update | 切换版本，原先运行的实例会重启；启动失败则恢复保留的兼容版本。 |
| Remove app | 移除代码，保留研究、账户、设置、专用运行时及独立控制器。 |
| Reinstall | 复用原目录和保留的数据。 |

## 按标签更新

先检查更新日志和支持范围，需要时用 Research Vault 备份，导出文件应保密。用经核实的新标签更新 GitHub 插件来源并安装插件，确认 Codex 将用的版本。让新插件**更新现有应用**，保留目录、端口与数据。刷新插件本身不会更新运行中的应用。检查返回的版本与状态，不要为绕过目录缺失或忙碌错误再建一个安装。

使用与[安装指南](INSTALL.zh-CN.md)相同的标签注册插件，然后请 Codex 更新现有应用。

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.47
codex plugin add docpin@docpin
```

固定标签不会自动跟进新版本，不得替换同一已发布版本的标签或包内容。应用更新会有短暂停机；Pi 在应用内经用户批准的更新另行处理。

## 自定义安装位置

安装与管理会核对安装 ID，显式指定的目录优先。请选择现有安装的实际目录。

```sh
/bin/sh "<PLUGIN_ROOT>/docpin.sh" --home "<EXISTING_APP_HOME>" status
```

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "<PLUGIN_ROOT>\docpin.ps1" -DocPinHome "<EXISTING_APP_HOME>" -Action status
```

不同目录对应不同研究空间。不要合并文件夹或复制账户文件；用 Research Vault 导出、导入研究。

## 卸载与重新安装

先停止并卸载应用，再移除插件。保留返回的 `controller_python` 和 `controller` 路径，即使没有插件缓存也能检查或停止原安装。仅移除插件不会终止独立应用进程。重装时指定原目录，可继续使用原研究与偏好。共享 Docker、其他容器、账户和全局包缓存不会被移除，也不安装自动系统服务或生命周期钩子。

## 单独删除数据

当前研究须在应用中明确清除，有冲突任务时拒绝执行。已保存的归档从 Vault 分别删除；导出文件和备份需自行清理。请到服务提供商处撤销 Pi/OpenAI 授权。常规卸载保留专用运行时与控制器，仍需使用时不要删除。请勿在公开问题中附上研究导出、凭据或整个应用目录。[隐私](../PRIVACY.zh-CN.md) · [故障排查](TROUBLESHOOTING.zh-CN.md)
