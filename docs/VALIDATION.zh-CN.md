# 验证范围

<p align="center"><a href="../README.zh-CN.md">DocPin</a> · <a href="VALIDATION.md" lang="en">English</a> · <a href="VALIDATION.ko.md" lang="ko">한국어</a> · <strong>简体中文</strong> · <a href="VALIDATION.ja.md" lang="ja">日本語</a></p>

历史应用测试与发行包检查的对象不同。[0.1.37 技术记录](RELEASE-0.1.37.zh-CN.md)单列该包的检查。文件完整性、脚本生成的回答、已安装环境中的真实模型回答分别验证不同属性，不能据此保证所有环境的安装成功或模型输出无误。

## 运行时基线

- **0.1.17** 在 Apple 芯片 Mac 与 Azure Windows x64 上验证原生安装、更新失败恢复和卸载重装。三种模式的真实模型冒烟测试验证的是连接情况。
- **0.1.19** Windows CI 检查安装位置、生命周期、保留状态及 SDK。实际服务单独测试；没有 Docker 的 CI 不等同于完整应用环境。
- **0.1.20** 在 Mac/Windows 验证原生更新、实际 Codex setup 和图标、安装重装与重启，并核对研究和账户哈希及安装标识。

0.1.21 更新了文档、声明、插件元数据与应用 `package.json` 版本。其他应用文件及 History 批准记录与冻结的 0.1.20 相同。分发检查验证这一边界。

## 分发检查

检查清单、路径安全、大小写冲突、元数据、有无新增钩子或 MCP、已知凭据模式、文档链接和 ZIP 可复现性。GitHub Actions 在 macOS、Windows 和 Linux 上检查分发包，不执行 Docker 服务或 Codex GUI 测试。另在隔离的 Codex 配置中验证匿名获取依赖和 GitHub 插件注册安装。公开记录与 CI 产物均不含用户账户或研究。

## 已知局限

仅支持 Apple 芯片 macOS 与 Windows x64。一次 Windows 首次打开后停留在加载状态，刷新后恢复，原因未确认。[故障排查](TROUBLESHOOTING.zh-CN.md)

已复核的回答或数学解释仍可能不完整或有误。模型可用性、外部访问及解析都可能失败，Quick 不能替代 Evidence 的独立复核。此版未调整已有的暗色主题对比度与登录模拟测试局限；这并非全面无障碍认证、全部历史 UI 测试通过或用少数回答所得的性能基准。私有 QA、研究和账户诊断保持私密，本说明不代表第三方审计。
