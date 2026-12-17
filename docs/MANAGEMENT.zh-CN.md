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

## 通过 GitHub 稳定通道更新

需要 Git 和支持 Git 插件市场的新版 Codex CLI。如果原插件不支持 `channel`，请先按照[安装指南](INSTALL.zh-CN.md)验证官方 ZIP 并解压到新目录，仅需一次。该目录即 `<PLUGIN_ROOT>`。不要覆盖应用或 Codex 缓存。

1. 请 Codex 将现有安装切换到 `stable`（`channel`）。此操作仅更改 DocPin 的 Git 注册，不替换应用。如果通道尚未发布，则保留原有注册。自定义、已禁用或由管理员配置的来源不会自动更改。
2. 请求检查更新（`check-update`）。Codex 启动时也可能先刷新插件。请核对已安装版本、实际运行版本、目标发行版、许可证和 ZIP 哈希。无需后台常驻服务。
3. 批准显示的版本后才会切换应用（`update`）。批准在15分钟内仅可使用一次。若目标变化、已过期或正在处理任务，请在任务完成后重新检查。应用若在运行则重启，若已停止则下次打开时验证。

连接到 `stable` 后，在 0.1.50 或更高版本的应用中打开主题按钮旁的 **DocPin updates**。默认手动检查。选择通知后，应用会自动检查，安装时间由您决定。选择 **Automatically update** 并保存后，应用将在空闲时安装，无需再次批准。应用关闭后会等到下次启动。

| macOS | Windows PowerShell |
| --- | --- |
| `/bin/sh "<PLUGIN_ROOT>/docpin.sh" channel` | `& "<PLUGIN_ROOT>\docpin.ps1" -Action channel` |
| `/bin/sh "<PLUGIN_ROOT>/docpin.sh" check-update` | `& "<PLUGIN_ROOT>\docpin.ps1" -Action check-update` |
| `/bin/sh "<PLUGIN_ROOT>/docpin.sh" update --approve <approval>` | `& "<PLUGIN_ROOT>\docpin.ps1" -Action update -Approve <approval>` |

若中断，请正常打开 DocPin。程序会确认应用和回答进程已启动，失败时恢复到先前的兼容版本。`status` 中的 `activation_pending` 为真表示尚未确认。不要覆盖研究目录、强制取消回答或创建第二套安装。Pi 需单独更新。本通道使用 GitHub 公开发行版及 Codex 注册，无需官方市场。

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
