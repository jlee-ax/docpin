# 故障排查

<p align="center"><a href="../README.zh-CN.md">DocPin</a> · <a href="TROUBLESHOOTING.md" lang="en">English</a> · <a href="TROUBLESHOOTING.ko.md" lang="ko">한국어</a> · <strong>简体中文</strong> · <a href="TROUBLESHOOTING.ja.md" lang="ja">日本語</a></p>

先运行插件的 **status** 和 **doctor** 检查安装状态，无需向模型提问。分享诊断信息时仅保留必要内容并脱敏。

| 症状 | 处理方式与注意事项 |
| --- | --- |
| Codex 未显示插件 | 检查来源注册与安装，待当前工作结束后重新打开 Codex。无需删除应用或研究数据。 |
| Docker 未安装或正在启动 | 按当前安装提示继续。WSL 2 重启后登录同一账户，不要再次发起安装。 |
| Windows 按用户卸载 Docker 后提示安装不完整 | 检查用户安装目录中的残留文件。DocPin 保留无法识别的文件，请勿删除其他 Docker 数据。 |
| 端口被占用 | 复用自己的实例或指定其他端口，不要终止不明进程。 |
| 目录非空且不归 DocPin 管理 | 核实应用目录与安装记录，不要覆盖文件或贸然新建研究空间。 |
| 有多个安装 | 选择要使用的现有目录，不要合并目录或复制账户文件。 |
| 需要认证 | 完成 DocPin 的官方 OpenAI 授权，不要在对话中粘贴凭据或复制 Codex 凭据。 |
| 模型不可用 | 在 Model settings 选择可用模型，测试连接后保存。模型不会自动替换。 |
| 一直显示文档加载或 Model settings | 检查 status、doctor，刷新一次。若仍存在请报告，不要重置研究或反复刷新。 |
| Quick 可用，Evidence 准备中 | 检查解析器状态，等待首次解析完成。Quick 回答未经过 Evidence 的独立复核。 |
| History 不可用 | 等待经复核的知识加入当前研究，仅打开 PDF 不会立即生成图谱。 |
| 更新或停止时显示忙碌 | 完成当前工作或明确批准取消，不要强行终止或反复重试。 |
| 下载或哈希校验失败 | 在可靠网络下重试一次。若仍失败请报告，不要关闭校验或使用不明镜像。 |

## 理论基础未产生新判定

草稿未通过输出校验时，可以使用剩余写作机会，以相同段落和模型设置重新起草。后台任务在研究空闲时继续，是否发布仍由独立复核决定。第二份草稿若仍无效，本次尝试结束。诊断仅记录违反的规则，不包含草稿和原文。

### 0.1.41 中耗尽尝试次数的引文错误

若 0.1.41 任务用完两次写作机会，并在独立复核前记录了 `quote` 错误，安装所有者可在 0.1.42 申请一次新判定。向私有端点 `POST /api/history/foundations` 提交原失败任务的 `scope_id`、`input_hash` 及其 `inputs` 中的候选键。

```json
{
  "action": "retry_failed_author",
  "scope_id": "<original research scope>",
  "input_hash": "<original job input hash>",
  "candidate_id": "<affected candidate id>"
}
```

`accepted: true` 表示已入队。DocPin 会重新核对原文和设置，由新草稿选取段落 ID，再将对应原文交给独立复核。原失败记录保留，独立复核对同一输入的否决仍然有效。

### 0.1.39 任务尚余一次写作机会

0.1.39 的部分写作失败没有记录原因。若本地运行日志能确认是输出校验失败，可通过同一私有接口以原任务参数申请重试一次。研究范围、来源指纹、固定段落、模型设置和剩余次数必须匹配。其他研究进行中也可保存请求，待任务恢复后使用剩余机会写作并独立复核。

### 0.1.39 任务在 0.1.40 中被替换时

在同一安装、同一连续研究中取任务被替换前后的两份日志快照。日志必须覆盖中间所有模型调用，证实剩余机会从未使用。使用两文件记录的 SHA-256，在应用目录中用随附 Python 运行：

```sh
python -B scripts/foundation_recovery_import.py --data-dir "<existing data directory>" --prior "<earlier journal>" --prior-sha256 "<earlier SHA-256>" --displaced "<later journal>" --displaced-sha256 "<later SHA-256>" --candidate-id "<candidate id>" --input-hash "<job input hash>"
```

然后提交上述私有重试请求。准备阶段不会改动当前日志或任务。快照含研究原文，请留在本机。无法证实有剩余机会时，工具会拒绝导入。

## Windows 首次启动的已知现象

一次 Windows 测试中，API 和启动资源正常，但文档与模型一直显示加载中。刷新一次后恢复，未重新安装或更改账户。原因尚未确定。

## 报告问题

在 [Issues](https://github.com/jlee-ax/docpin/issues) 提供版本、系统和 CPU、相关 Codex/Docker 版本、步骤、预期与实际结果以及脱敏的错误信息。请用非机密资料复现，勿附个人路径、令牌、账户文件、私密文档、导出文件或完整日志。安全问题请[私密报告](https://github.com/jlee-ax/docpin/security/advisories/new)。
