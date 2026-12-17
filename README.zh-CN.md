<h1 align="center"><img src="plugins/docpin/assets/docpin-brand.png" width="44" height="44" alt=""> DocPin</h1>

<p align="center">
  <a href="#评估结果"><img src="docs/images/badges/evidence.png" width="290" height="55" alt="Evidence：基于原文的推导"></a>
  <a href="#保存回答与复用证据"><img src="docs/images/badges/history.png" width="256" height="55" alt="History：跨文献追溯来源"></a>
  <br />
  <a href="#安装"><img src="docs/images/badges/codex.png" width="95" height="24" alt="Codex 插件"></a>
  <a href="https://pi.dev/"><img src="docs/images/badges/pi.png" width="79" height="24" alt="Pi 运行框架"></a>
  <a href="docs/license.zh-CN.md"><img src="docs/images/badges/license.png" width="165" height="24" alt="源码可查阅的许可证（Source-Available License）"></a>
  <a href="#安装"><img src="docs/images/badges/windows.png" width="98" height="24" alt="Windows x64"></a>
  <a href="#安装"><img src="docs/images/badges/macos.png" width="145" height="24" alt="macOS · Apple 芯片"></a>
</p>

<p align="center"><a href="README.md" lang="en">English</a> · <a href="README.ko.md" lang="ko">한국어</a> · <strong>简体中文</strong> · <a href="README.ja.md" lang="ja">日本語</a></p>

<p align="center">
  DocPin 会针对每个问题制定研究计划，先明确需要从文献中找到哪些证据。<br />
  回答会区分作者在原文中报告的事实与 DocPin 据此推导出的结论。
</p>

<h3 align="center">目录</h3>

<p align="center">
  <a href="#安装">安装</a><br />
  <a href="#数据处理">数据处理</a><br />
  <a href="#主要功能">主要功能</a><br />
  <a href="#系统架构">系统架构</a><br />
  <a href="#评估结果">评估结果</a><br />
  <a href="#常见问题">常见问题</a><br />
  <a href="#使用条款">使用条款</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce) and (prefers-color-scheme: dark)" srcset="docs/images/research-workspace-dark.png">
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/images/research-workspace.png">
    <source type="image/avif" srcset="docs/media/docpin-overview-1600-loop-e8d74ab2f68c.avif">
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/research-workspace-dark.png">
    <img src="docs/images/research-workspace.png" width="800" alt="DocPin 使用概览：研究问题、引用的原文及回答">
  </picture>
</p>

<sub>[观看概览动画（58 秒）](docs/media/docpin-overview-1600-loop-e8d74ab2f68c.avif?raw=1) · [动画制作说明](docs/SCREENSHOTS.zh-CN.md#animated-overview)</sub>

1. DocPin 是一款用于研读 PDF 文献的 Codex 插件。针对每个问题，它先明确推导结论所需的前提，再从当前文献中寻找依据，必要时查阅外部来源。在此过程中梳理出的概念及其关系可为后续研究提供线索。
2. 即使使用**轻量级语言模型**，DocPin 也能展开论文略去的计算，推导结果成立的条件，无需单独配置嵌入模型或本地 GPU。撰写与复核使用同一组固定的原文材料。模型在独立复核时判断证据能否支持推理，以及回答在多大程度上解决了问题。DocPin 通过模型运行框架 **Pi**，使用你关联的 OpenAI 账户调用所选模型。新安装的 DocPin 默认使用 GPT‑6 Luna；你可以更换模型，也可以分别调整各角色的推理强度。[GPT‑5.5 与 GPT‑6 Luna 评估记录](#评估结果)
3. **Quick** 解答与当前文献有关的问题，并可按要求定位段落、编辑批注。**Evidence** 查阅原文，核实回答问题所需的前提，再推导这些前提能够支持的结论。**History** 根据以往研究中积累的概念及其关系找到相关文献，并针对新问题重新查阅原文。

### DocPin 适合解决哪些问题

- 选中难懂的段落，了解术语在文中的含义，或理清作者的论证。
- 比较不同研究对同一概念的定义，以及各自采用的假设。
- 在新的条件下应用已发表的方法，判断哪些结论仍然成立，哪些假设还需要证据。

## 安装

DocPin 支持**搭载 Apple 芯片的 Mac 和 x64 架构的 Windows 电脑**。本指南使用 [v0.1.50](https://github.com/jlee-ax/docpin/releases/tag/v0.1.50)。各版本的变化可查阅[更新日志](CHANGELOG.zh-CN.md)。

**<img src="docs/images/badges/step-register.png" width="43" height="22" alt="第 1 步"> 注册插件** → **<img src="docs/images/badges/step-launch.png" width="43" height="22" alt="第 2 步"> 安装并打开 DocPin**

<details open>
<summary><img src="docs/images/badges/step-register.png" width="43" height="22" alt="第 1 步"> 注册 Codex 插件</summary>

[下载 ChatGPT 桌面应用](https://chatgpt.com/download/) · [安装 Codex CLI](https://learn.chatgpt.com/docs/codex/cli)

在 macOS 的“终端”或 Windows 的 PowerShell 中运行以下命令。

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.50
codex plugin add docpin@docpin
```

<sub>如果您使用版本标签注册了插件，只需[切换到稳定通道](docs/MANAGEMENT.zh-CN.md)一次，即可启用插件自动更新。</sub>

</details>

**<img src="docs/images/badges/step-launch.png" width="43" height="22" alt="第 2 步"> 安装并打开 DocPin**

在 ChatGPT 桌面应用中打开 **Codex 对话**，输入以下请求。

```text
Install DocPin and open it.
```

- **Mac：** Codex 会启动安装。
- **Windows：** 在文件资源管理器中打开 Codex 指定的文件夹，双击 **DocPin Setup.cmd**。如果系统隐藏了文件扩展名，文件名会显示为 **DocPin Setup**。

<details open>
<summary>Docker Desktop 与 OpenAI 账户</summary>

- 如果尚未安装 Docker，DocPin 会先征得你的同意，再打开 **Docker Desktop** 官方安装程序。请阅读 Docker 的条款，并按系统提示授权。如果安装期间 Windows 需要重启，重新登录原 Windows 账户即可自动继续安装。[Docker Desktop 文档](https://docs.docker.com/desktop/)
- 如果 DocPin 显示 **Sign in to Pi**，请关联用于调用模型的 OpenAI 账户。即使已登录 Codex，也需要单独为 Pi 授权。[关于 Pi](https://pi.dev/) · [Pi 的 OpenAI 账户授权指南](https://docs.pi.dev/latest/subscriptions#chatgpt-plan)

</details>

从 DocPin 0.1.50 起，只需启用一次 **Automatically update**，应用就会自动安装后续稳定版，无需逐次确认。DocPin 会根据当前研究任务的状态安排安装和重启时间。

选择 **Notify me when updates are available** 后，DocPin 会自动检查更新并在有新版本时发出通知，安装时间由您决定。默认的 **Manual updates** 模式仅在您主动检查时查询新版本。

<sub>**Automatically update** 已在搭载 Apple 芯片的 Mac 和 x64 架构的 Windows 电脑上通过验证。DocPin 连接到 `stable` 后即可使用此选项。</sub>

<table align="center">
  <thead>
    <tr><th align="center">Automatic Update Settings</th></tr>
  </thead>
  <tbody>
    <tr>
      <td align="center">
        <a href="docs/images/automatic-update-settings.png"><img src="docs/images/automatic-update-settings.png" width="472" alt="DocPin 0.1.50 中已选中 Automatically update，并展开了测试版 0.1.51 的发行详情" title="图中的 0.1.51 是用于验证更新功能的测试版本。"></a>
      </td>
    </tr>
  </tbody>
</table>

[安装指南](docs/INSTALL.zh-CN.md) · [更新设置](docs/MANAGEMENT.zh-CN.md#通过-github-稳定通道更新) · [故障排查](docs/TROUBLESHOOTING.zh-CN.md) · [安装与恢复验证记录](docs/evaluation/installation.zh-CN.md)

## 数据处理

| 操作 | 数据处理方式 |
| --- | --- |
| 研究数据存储 | PDF 原文、批注、问题、回答及知识图谱保存在本地数据目录。 |
| 模型推理 | 在撰写回答、独立复核或后台分析时，DocPin 可能通过 Pi 将问题、文献段落、选中内容和页面图像发送给你选用的 OpenAI 模型。这些材料的使用与保留遵循所关联账户的政策。 |
| 外部文献检索 | DocPin 向搜索服务发送检索词，并从选定的网站获取文献。搜索请求不包含上传的 PDF、文档正文或选中的段落。 |
| 数据保留 | 卸载应用后，研究数据和设置仍保留在本机上。 |

[隐私政策](PRIVACY.zh-CN.md)说明了 DocPin 会将哪些数据发送到外部服务。如需报告安全漏洞，请参阅[安全政策](SECURITY.zh-CN.md)。

## 主要功能

DocPin 可以核对公式中变量的取值范围、表中数据的测量条件，以及图中坐标轴和图例的含义。打开经过复核的引文，即可查看回答所依据的段落或图表。例如，一篇论文给出了两种方法的成本和成功率，你可以调整其中一项成本假设，让 DocPin 算出两种方法的盈亏平衡点。

如果两篇论文依赖同一假设，可以比较各自的哪些结论用到了它。DocPin 会梳理你读过的文献之间的这些关系。在 **Theoretical foundations（理论基础）** 视图中，可以查看研究结论依赖哪些前提，以及哪些原理有助于解释研究结果。

### 如何选择研究模式

<table>
  <thead>
    <tr>
      <th width="136">模式</th>
      <th>适用场景</th>
      <th>使用要点</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td><img src="docs/images/badges/mode-quick.png" width="22" height="22" align="middle" alt="">&nbsp;<strong>Quick</strong></td>
      <td>在阅读时弄清概念、定位段落，或给原文加下划线、编辑笔记。</td>
      <td>若要将某种解读用作后续推理的前提，请切换到 <strong>Evidence</strong>，对照原文核实，并对推理进行独立复核。</td>
    </tr>
    <tr>
      <td><img src="docs/images/badges/mode-evidence.png" width="22" height="22" align="middle" alt="">&nbsp;<strong>Evidence</strong></td>
      <td>综合证据推导结论，或检验条件改变后某项结果是否仍然成立。</td>
      <td>注意区分原文报告的事实，以及依赖额外假设或计算的结论。</td>
    </tr>
    <tr>
      <td><img src="docs/images/badges/mode-history.png" width="22" height="22" align="middle" alt="">&nbsp;<strong>History</strong></td>
      <td>根据先前研究中的概念重新找到相关论文，或比较同一假设在不同研究中的作用。</td>
      <td>图谱中的关系可帮助定位来源。沿回答中的引文回到原文，可查看各篇论文究竟为比较提供了什么依据。</td>
    </tr>
  </tbody>
</table>

### 使用示例

<table>
  <tbody>
    <tr>
      <td width="33%" valign="top">
        <strong>Quick</strong><br />
        <a href="docs/media/research-examples/01-Quick-Reading-Notes-Shorter-Transitions.gif"><img src="docs/media/research-examples/01-Quick-Reading-Notes-Shorter-Transitions.gif" alt="定位文献段落并为所选文本保存笔记" width="100%"></a><br />
        <a href="docs/media/research-examples/01-Quick-Reading-Notes-Shorter-Transitions.gif"><img src="docs/images/badges/mode-quick.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>就文献提问，编辑批注</strong></a><br />
        Quick 根据当前文献和最近的对话回答问题。跳转到相关段落后，可以自行添加下划线或编辑笔记，也可以让 Quick 代为操作。
      </td>
      <td width="33%" valign="top">
        <strong>Evidence</strong><br />
        <a href="docs/media/research-examples/02-Evidence-Simulator-Follow-Up.gif"><img src="docs/media/research-examples/02-Evidence-Simulator-Follow-Up.gif" alt="用论文报告的测量值推导出的阈值及计算过程" width="100%"></a><br />
        <a href="docs/media/research-examples/02-Evidence-Simulator-Follow-Up.gif"><img src="docs/images/badges/mode-evidence.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>根据已发表的结果推导新结论</strong></a><br />
        DocPin 会区分论文已确立的前提与你额外引入的假设。对于定量结果，可查看所用公式、测量值和中间计算步骤。
      </td>
      <td width="33%" valign="top">
        <strong>Evidence</strong><br />
        <a href="docs/media/research-examples/03-Evidence-Neal-Positivity.gif"><img src="docs/media/research-examples/03-Evidence-Neal-Positivity.gif" alt="选中的公式、公式成立的条件及推荐的后续问题" width="100%"></a><br />
        <a href="docs/media/research-examples/03-Evidence-Neal-Positivity.gif"><img src="docs/images/badges/mode-evidence.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>分析结论成立的条件</strong></a><br />
        对照原文核实推导所需的假设，也可以选中 PDF 中的公式或图形继续追问。如果 DocPin 推荐了后续问题，点击即可进一步探究尚未解决之处。
      </td>
    </tr>
    <tr>
      <td width="33%" valign="top">
        <strong>History</strong><br />
        <a href="docs/media/research-examples/04-History-Replay-Provenance.gif"><img src="docs/media/research-examples/04-History-Replay-Provenance.gif" alt="从知识图谱中的概念关系打开对应的原文段落" width="100%"></a><br />
        <a href="docs/media/research-examples/04-History-Replay-Provenance.gif"><img src="docs/images/badges/mode-history.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>追溯概念关系的出处</strong></a><br />
        在知识图谱中选中一项关系，即可打开支持这项关系的原文段落。
      </td>
      <td width="33%" valign="top">
        <strong>History</strong><br />
        <a href="docs/media/research-examples/05-History-One-Shot-and-Replay.gif"><img src="docs/media/research-examples/05-History-One-Shot-and-Replay.gif" alt="不同论文的实验条件对比及所引用的表格" width="100%"></a><br />
        <a href="docs/media/research-examples/05-History-One-Shot-and-Replay.gif"><img src="docs/images/badges/mode-history.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>跨文献比较证据</strong></a><br />
        沿引文比较不同研究的假设、方法和结果，判断哪些结论依赖于特定的研究条件。
      </td>
      <td width="33%" valign="top">
        <strong>History</strong><br />
        <a href="docs/media/research-examples/06-History-Local-to-Shared-v3.gif"><img src="docs/media/research-examples/06-History-Local-to-Shared-v3.gif" alt="理论基础从 Local 调整为 Shared，以及支持调整的原文" width="100%"></a><br />
        <a href="docs/media/research-examples/06-History-Local-to-Shared-v3.gif"><img src="docs/images/badges/mode-history.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>查看理论基础的排序与重新评估</strong></a><br />
        DocPin 优先列出结论在形式上必需的前提，其次列出用于解释结果的原理。在同一类别中，有原文依据且具有多种不同用途的条目（<code>Shared</code>）优先。重新评估后，概念的分类与排序都可能变化。
      </td>
    </tr>
  </tbody>
</table>

## 系统架构

<a name="what-a-citation-supports-and-how-a-derivation-is-checked"></a>

### 引文支持哪些判断，DocPin 如何复核推导

<img src="docs/images/badges/mode-evidence.png" width="20" height="20" align="middle" alt="">&nbsp;<strong>Evidence</strong> 记录每项推导所需的前提。比如，用论文中的受试者人数计算一个新的比例，即使各组人数都抄对了，分母选错仍会得出错误结果。若有前提无法确立，DocPin 会注明这一限制，并单独评估现有证据能够推出什么。

[![Evidence 从查找依据到复核回答的流程，以及后续推导引用前一步原文的条件](docs/images/evidence-method.png)](docs/images/evidence-method.svg)

*图 1. 上半部分展示从调查原文、撰写回答到独立复核的过程。下半部分说明后续推导在什么条件下可以引用同一段原文，作为其中一个前提的依据。*

**Pi** 负责模型调用和会话管理，**DocPin** 则为各角色指定输入和工具权限。撰写与复核使用相同文献版本中的相同段落。语义复核检查回答是否忠实于原文、是否回应了问题。另一次独立的数学与科学推理复核则检查给定条件和中间步骤能否推出结论。DocPin 使用 SHA-256 哈希值，将每条复核记录与接受复核的确切回答文本和输入绑定。回答一经修改，便须依据同一组来源重新复核。

计算结果可以引用提供某个输入量的段落。要复用先前的引文，DocPin 会先检查段落级复核是否已认定该段原文支持同一前提。语义复核和数学复核也都必须确认后续推导用到了这一前提。软件校验复核记录对应的来源与回答文本；推理是否成立则由模型判断。

- <img src="docs/images/badges/mode-quick.png" width="20" height="20" align="middle" alt="">&nbsp;<strong>Quick</strong> 根据当前文档和最近对话作答，必要时读取更多页面文本。修改批注前，DocPin 会定位相应的文本范围或批注 ID，并核对文档和批注的版本。Quick 回答不经过 Evidence 的独立复核。

### 保存回答与复用证据

向服务器发送回答前，DocPin 会先保存回答及其复核记录。恢复中断的任务时，DocPin 会核对请求、原文版本和执行设置。如果服务器尚未确认收到回答，DocPin 会重发已保存的回答，再核对服务器返回的请求 ID、状态和已存文本。知识图谱仍在更新时，你就可以阅读已通过复核的回答。

[![回答的交付流程，以及将已复核的知识加入图谱的独立流程](docs/images/evidence-execution-continuity.png)](docs/images/evidence-execution-continuity.svg)

*图 2. 服务器保存符合条件的回答时，会同时标记其中的引文，供 History 稍后处理。即使后续处理延迟或失败，已保存的回答仍可使用。*

- <img src="docs/images/badges/mode-history.png" width="20" height="20" align="middle" alt="">&nbsp;<strong>History</strong> 可以在你提问之前，从 PDF 中提取概念及其关系。该文献版本完成分析后，通过复核的 Evidence 回答所引用的段落可进一步补充图谱。
  - **筛选候选概念。** DocPin 查询 SQLite，找出当前有效的文献，以及带有当前文献版本引用的节点。模型比较概念名称、别名和摘要，缩小文献范围，再选出值得核查的节点对，判断它们是否表示同一概念，或是否具有应用、扩展等关系。
  - **判定关系。** 对每对候选节点，DocPin 分别取回两份文献相应版本中的原文段落。若独立复核确认两个节点表示同一概念，DocPin 会将其合并；若确认二者具有特定关系，则按相应类型记录一条有向边。SQLite 保存两端各自的文献 ID、分析版本和原文条目 ID。
  - **为新问题检索原文。** DocPin 通过子串匹配，在概念名称、别名和摘要中查找起始节点。先返回起始节点，再使用个性化 PageRank 对沿图谱最多四跳可达的其他节点排序。即使某个概念已列入 **Theoretical foundations**，要用它论证新回答中的观点，DocPin 仍会重新检索相关段落。跨文献比较需依据双方原文独立复核。

  > <sub>检索从术语匹配处开始，沿图谱中邻近的关系展开。若某篇文献采用不同术语，且从起始节点出发四跳内无法到达，DocPin 就可能漏掉它。</sub>

[研究计划与前提依赖关系](plugins/docpin/app/extensions/evidence-obligation-graph.js) · [Evidence 执行流程](plugins/docpin/app/scripts/pi_evidence_answer.mjs) · [回答与引文复核](plugins/docpin/app/extensions/answer-quality.js) · [Quick 文献检索](plugins/docpin/app/extensions/quick-reader.js) · [History 原文检索](plugins/docpin/app/extensions/history-mode.js)

## 评估结果

Evidence 和 History 的历史记录包含 **1,031 次请求**，涉及 **477 种不同的问题表述**。其中 243 份回答保留了核查全部本地引文所需的文献版本。在<strong>其中 242 份回答（99.6%）</strong>中，每一处本地引文都能追溯到具体的原文条目及其所在页。

从这 242 份回答中选取 36 个不同的问题，每个问题抽取一处引文，与回答中的相应陈述对照。36 处引文中，<strong>13 处（36.1%）</strong>直接支持该陈述，<strong>20 处（55.6%）</strong>提供了推理所用的输入量或前提。同一样本中另选 5 个问题独立复算，**其中 4 个**的结果与 DocPin 的回答一致。[评估范围与逐项结果](docs/evaluation/citation-audit.zh-CN.md)

以下两例说明如何判断 DocPin 的回答是否成立。第一例要求推导最后一个周期不完整时的损失差，并解释所得下界在 C = 2 时能说明什么。第二例要求区分两份原文各自能够识别和仍无法确定的因果方向。截图展示用原来的韩语问题重新提问后得到的回答。

<table>
  <thead>
    <tr>
      <th width="50%" align="left" valign="top">Evidence · 最后一个周期不完整时，长期平均损失差是否仍然存在？</th>
      <th width="50%" align="left" valign="top">History · 在给定假设下，两个例子各能识别哪些因果方向？</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td width="50%" align="left" valign="top"><a href="docs/evaluation/images/evidence-focus.png"><img src="docs/evaluation/images/evidence-focus.png" width="100%" alt="① 原文给出的三步下界，② 回答对剩余一步或两步的计算，③ 边界情况 C = 2"></a></td>
      <td width="50%" align="left" valign="top"><a href="docs/evaluation/images/history-focus.png"><img src="docs/evaluation/images/history-focus.png" width="100%" alt="① Neal 文献的引文，② Runge 的例子可识别的结构，③ Neal 图中可识别的范围"></a></td>
    </tr>
    <tr>
      <td width="50%" align="left" valign="top"><strong>① 论文给出的下界。</strong> 论文给出一个三步周期内 Adam 与最优固定决策之间累积损失差的下界 2C − 4。C 是第一步的损失系数。</td>
      <td width="50%" align="left" valign="top"><strong>① 共同前提。</strong> 两个例子都在因果马尔可夫假设和忠实性假设下，根据观测到的独立关系推断因果结构。</td>
    </tr>
    <tr>
      <td width="50%" align="left" valign="top"><strong>② 回答补充的计算。</strong> 最后一个周期若只执行一步，损失差的增量恰好为 2C；若执行两步，合计增量大于 2C − 2。两项结果均与独立计算一致。</td>
      <td width="50%" align="left" valign="top"><strong>② Runge 的例子能识别什么。</strong> 在重新运行得到的回答中，DocPin 利用观测到的独立关系和时间先后顺序，在无隐匿混杂的假设下排除了两端变量之间的直接边，并识别出以中间变量为碰撞点的结构。 <a href="docs/evaluation/images/runge-focus.png">查看 Box 2 与回答</a></td>
    </tr>
    <tr>
      <td width="50%" align="left" valign="top"><strong>③ 下界能说明什么。</strong> 当 C &gt; 2 时，长期平均损失差具有正下界。当 C = 2 时，仅凭该下界无法判断平均损失差是否趋于零。</td>
      <td width="50%" align="left" valign="top"><strong>③ Neal 的例子仍无法确定什么。</strong> 链式结构与共同原因结构蕴含相同的条件独立关系。回答正确解释了为何仅凭这一信息无法区分两种结构，与图 11.2 一致。</td>
    </tr>
    <tr>
      <td width="50%" align="left" valign="top"><a href="docs/evaluation/research-cases.zh-CN.md#evidence">对照证明原文（第 10–11 页）复算并重新提问</a> · <a href="docs/evaluation/images/evidence.png">查看完整截图</a></td>
      <td width="50%" align="left" valign="top"><a href="docs/evaluation/research-cases.zh-CN.md#history">原文对照与重新提问的结果</a> · <a href="docs/evaluation/images/history.png">查看完整截图</a></td>
    </tr>
  </tbody>
</table>

> <sub>两例均在 DocPin 0.1.43 中使用 GPT‑6 Luna 运行。[运行条件](docs/evaluation/research-cases.zh-CN.md#run-conditions) · [评估标准](docs/evaluation/research-cases.zh-CN.md#assessment-criteria) · [GPT‑5.5 撰写与复核耗时](docs/evaluation/writing-time.zh-CN.md)</sub>

## 常见问题

<img src="docs/images/badges/faq-q.png" width="22" height="22" alt="问"> **我能使用已有的 OpenAI 账户吗？需要 API 密钥吗？**<br />
<img src="docs/images/badges/faq-a.png" width="22" height="22" alt="答"> 如果你的 OpenAI 账户有权使用 Codex 模型，即可通过 Pi 使用该账户，无需单独申请 API 密钥。模型用量受该账户的额度限制。请在 **Model settings** 中选择模型并测试连接。

<img src="docs/images/badges/faq-q.png" width="22" height="22" alt="问"> **打开第一份 PDF 后只能用 Quick。什么时候能用 Evidence 和 History？**<br />
<img src="docs/images/badges/faq-a.png" width="22" height="22" alt="答"> PDF 的正文、表格和图形处理完毕后即可使用 Evidence。经过独立复核的概念及其关系加入当前项目的知识图谱后，即可使用 History。

<img src="docs/images/badges/faq-q.png" width="22" height="22" alt="问"> **不同项目的论文和知识图谱可以分开保存吗？**<br />
<img src="docs/images/badges/faq-a.png" width="22" height="22" alt="答"> 选择 **Research Vault → New research** 即可保存当前项目并开始新项目。重新打开已保存的项目，即可继续使用其中的文献和知识图谱。

<img src="docs/images/badges/faq-q.png" width="22" height="22" alt="问"> **在另一台电脑上登录后，也能看到原来的研究吗？**<br />
<img src="docs/images/badges/faq-a.png" width="22" height="22" alt="答"> 研究数据保存在原来的电脑上。在 **Research Vault** 中导出 `.docpin` 文件，再在另一台电脑的 DocPin 中选择 **Import** 导入。如需在新电脑上调用模型，还须在该电脑上关联账户。

## 使用条款

[**DocPin Source-Available License 1.1**](docs/license.zh-CN.md) 允许个人使用、研究使用和组织内部使用（包括企业内部业务），也允许为这些用途私下修改 DocPin。未经修改的官方版本可以作为免费 Web 服务向外部用户开放。免费托管修改版或向组织外另行分发副本，须事先获得书面许可。禁止出售原版或修改版，也禁止向外部用户收取托管服务的使用费。完整条款见 [v0.1.50 随附的许可证](https://github.com/jlee-ax/docpin/blob/v0.1.50/LICENSE)。

欢迎在 [GitHub Issues](https://github.com/jlee-ax/docpin/issues) 中反馈问题，或从自己的 fork 提交拉取请求（PR）。贡献者保留对所提交代码和文档的著作权，并在 PR 表单中同意将其纳入 GitHub 官方发行版和插件市场发行版。是否合并到 `main` 由维护者决定。

### 第三方组件

> **随插件提供**<br>
> [PDF.js](https://mozilla.github.io/pdf.js/) 在浏览器中显示 PDF 原文，[KaTeX](https://katex.org/) 为回答中的数学公式排版。
>
> **安装时下载**<br>
> [Pi](https://pi.dev/) 通过你关联的 OpenAI 账户调用所选模型。[Docling Serve](https://github.com/docling-project/docling-serve) 从文献中提取正文和表格，[SearXNG](https://docs.searxng.org/) 用于检索外部资料。

各组件适用各自的许可证，详情见[第三方声明](THIRD_PARTY_NOTICES.zh-CN.md)。
