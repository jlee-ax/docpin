# GPT‑5.5 的回答撰写与复核耗时

<p align="center"><a href="../../README.zh-CN.md">DocPin</a> · <a href="writing-time.md" lang="en">English</a> · <a href="writing-time.ko.md" lang="ko">한국어</a> · <strong>简体中文</strong> · <a href="writing-time.ja.md" lang="ja">日本語</a></p>

2026 年 9 月的两个开发版本使用相同的 [OptDist](https://arxiv.org/abs/2408.08585v1) 问题、19 个原文条目和 4 份图像判读记录。改动只涉及如何向写作模型呈现各前提的证据。两版均使用 Pi 0.80.6 和 GPT‑5.5，撰写与独立语义复核的推理强度均为 high。

| 撰写与复核 | 第一次 | 第二次 | 平均 |
| --- | ---: | ---: | ---: |
| 变更前 | 340.0 s | 356.9 s | 348.5 s |
| 变更后 | 231.7 s | 281.5 s | 256.6 s |

四份回答均通过首次独立复核与公式渲染检查。该题的平均撰写与复核时间下降 26.4%。变更版另有 48.6 秒的证据准备时间，未计入该区间。早期一次 251.1 秒的基线运行因未安装 KaTeX 而排除。每种条件计时两次，未控制服务商缓存或排队延迟。结果仅适用于同一问题在证据已就绪后的撰写与复核阶段，不能说明端到端延迟、准确率差异或模型排名。[逐次耗时与排除记录](records/gpt55-comparison.json)
