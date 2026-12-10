# 两项研究问题的回答与原文核对

<p align="center"><a href="../../README.zh-CN.md">DocPin</a> · <a href="research-cases.md" lang="en">English</a> · <a href="research-cases.ko.md" lang="ko">한국어</a> · <strong>简体中文</strong> · <a href="research-cases.ja.md" lang="ja">日本語</a></p>

<a name="run-conditions"></a>

## 运行条件

2026 年 12 月 10 日（韩国时间），在 Apple 芯片、macOS 26.3、DocPin 0.1.43、Pi 0.87.1、GPT‑6 Luna 环境中用韩语输入两道题，均未附选区。Evidence 无历史对话；首次 History 评估有两条先前消息。之后从空白对话运行，再用 **Answer again** 重答。

Evidence 的探索、编排和来源充分性判断使用 medium，规划、撰写、回答复核及视觉检查使用 high。History 的编排为 medium，回答复核为 high。截图保留窗口尺寸、浏览器缩放、面板比例和 PDF 缩放（130%），编号边框标出实际界面的查阅位置。

<a name="assessment-criteria"></a>

## 评估标准

- Evidence 须找出原文的前提，推导剩余各步情形的损失，区分 C > 2 的正下界与 C = 2 时仅凭下界无法得出的结论。
- History 须说明 Runge 的例子在何种假设下识别什么、Neal 的例子留下什么未定，并分别引用正确的来源。

标准在首次运行前确定，回答和引文的核对独立于 DocPin 自身的充分性判定。

## Evidence

**问题（译文）**　在 Reddi 等人的 Adam 反例中，如果在新周期执行一步或两步后停止，平均损失差仍不趋于零吗？从论文前提出发推导各余数情形的差，并解释第一步系数 C = 2 时该下界能说明什么。

首次请求使用 23 页全文，文档准备失败，未返回回答。重跑使用原问题和 PDF 第 10–11 页节选。提取文本与 115 dpi 页图各自的 SHA-256 均与原页一致。回答引用了节选和公开论文。[Reddi 等，附录 A](https://arxiv.org/pdf/1904.09237#page=10)

| 核查项 | 结果 |
| --- | --- |
| 原文前提 | 可行区间 [−1, 1]，每周期从 +1 开始，最优固定决策为 −1，损失依次为 Cx、−x、−x。整周期差的下界为 2C − 4。 |
| 周期余项 | 一步为 C − (−C) = 2C，若下一决策为 a，两步合计 2C − 1 − a。原文有 0 < a < 1，因此合计严格大于 2C − 2。重跑的回答将各余项加到完整周期的下界上。 |
| 长期平均 | C > 2 时，无论余数为何，平均差的下极限至少为 (2C − 4)/3 > 0。C = 2 时完整周期的下界为零，余项对平均值的贡献趋于零，仅凭该界不能断定实际平均差是否趋于零。 |

另行核对了代数，并用 540 组有理数输入与停止时间检查和式及符号。这是计算检查的组合数，不是独立运行模型的次数。[原文与回答](images/evidence.png)

## History

**问题（译文）**　在 Runge 等人讨论的 PCMCI+ 示例和 Neal 的《Introduction to Causal Inference》中，在因果马尔可夫和忠实性假设下能识别哪些结构？请分别引用原文，区分观测独立关系所确定和未确定的部分。

首次回答解释了 Runge 例中的碰撞点和时间顺序，但遗漏两端变量之间没有直接边的结论及无隐匿混杂的假设。回答指出 Neal 例中的链式结构与共同原因结构具有相同的独立性模式，却未明示无环性和因果充分性。两篇文献的引文均可打开。

空白对话的回答补上了缺边结论，但表格和公式显示为纯文本，回答中的引文无法打开。README 展示随后通过 **Answer again** 得到的回答，其中有比较表和 11 个引文按钮。打开引文核对了以下两点。

- **Runge**　在给定假设下，独立关系与时间顺序排除两端间的直接边并识别出碰撞点。另一同期连接仍无法定向。[Box 2，PDF 第 16 页](https://causalinferencelab.com/wp-content/uploads/2023/06/Runge_Causal_Inference_for_Time_Series_NREE.pdf#page=16) · [原文与回答](images/runge-focus.png)
- **Neal**　两个方向的链式结构和共同原因结构都可能蕴含相同的条件独立关系。重答列出马尔可夫、忠实性、因果充分性和无环性假设，将两个链方向合并说明。[图 11.2，PDF 第 109 页](https://www.bradyneal.com/Introduction_to_Causal_Inference-Dec17_2020-Neal.pdf#page=109) · [回答与引文](images/history.png)

重跑使用同一问题。这两例说明如何判定具体回答，不能估计模型总体准确率或重跑成功率。
