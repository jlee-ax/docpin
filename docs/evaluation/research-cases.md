# Two research questions checked against their sources

<p align="center"><a href="../../README.md">DocPin</a> · <strong>English</strong> · <a href="research-cases.ko.md" lang="ko">한국어</a> · <a href="research-cases.zh-CN.md" lang="zh-CN">简体中文</a> · <a href="research-cases.ja.md" lang="ja">日本語</a></p>

## Run conditions

The two questions were entered in Korean on December 10, 2026 (Korea Standard Time), in DocPin 0.1.43 running on Apple silicon, macOS 26.3, with Pi 0.87.1 and GPT‑6 Luna. Neither question included a selected passage. The Evidence runs had no prior chat context. The initial History assessment included two earlier messages. A later run started from an empty chat and was repeated with **Answer again**.

Evidence used medium reasoning effort for exploration, orchestration and source sufficiency, and high effort for planning, drafting, answer review and visual inspection. History used medium effort for orchestration and high effort for answer review. The screenshots preserve the open tab's window size, browser zoom, panel proportions and PDF zoom (130%). The numbered outlines mark areas of the recorded interface.

## Assessment criteria

| Case | What the answer had to establish |
| --- | --- |
| Evidence | Identify the published premises, derive the loss for each possible partial cycle, and distinguish a positive lower bound for C > 2 from the inconclusive bound at C = 2. |
| History | State what the Runge example identifies and under which assumptions, explain what Neal's example leaves undetermined, and link each conclusion to the correct source. |

These criteria were set before the initial runs. The written answers and cited passages were checked separately from DocPin's own sufficiency decisions.

## Evidence

**Question (translated).** In Reddi et al.'s Adam counterexample, does the average loss gap still fail to vanish if the run ends one or two steps into a cycle? Derive the gap for each remainder from the paper's premises. What does the lower bound establish when the first-step coefficient C equals 2?

The first request used the full 23-page paper. Document preparation failed, and no answer was returned. The rerun used the same question and an extract of PDF pages 10–11. The extracted text and the page images rendered at 115 dpi matched those of the original pages by SHA-256. The answer cited both the extract and the public paper. [Reddi et al., Appendix A](https://arxiv.org/pdf/1904.09237#page=10)

| Check | Finding |
| --- | --- |
| Published premises | The feasible interval is [−1, 1], each cycle starts at +1, the best fixed decision is −1, and the losses are Cx, −x and −x. The paper gives a lower bound of 2C − 4 for a full cycle. |
| Partial cycle | One remaining step contributes C − (−C) = 2C. If the next decision is a, two remaining steps contribute 2C − 1 − a. The source gives 0 < a < 1 in this example, so the latter contribution is strictly greater than 2C − 2. The rerun added each remainder to the bound for the completed cycles. |
| Limiting average | For C > 2, the lower limit of the average gap is at least (2C − 4)/3 > 0, regardless of the remainder. For C = 2, the bound from the completed cycles is zero and the remainder's contribution to the average vanishes. This bound alone cannot determine whether the actual average converges to zero. |

The algebra was checked directly, and the sums and signs were also tested on 540 combinations of rational inputs and stopping times. These combinations are calculation checks. They are not independent model runs. [Recorded answer alongside the source](images/evidence.png)

## History

**Question (translated).** In the PCMCI+ example discussed by Runge et al. and in Neal's *Introduction to Causal Inference*, which causal structures can be identified under the causal Markov and faithfulness assumptions? Use each source to distinguish what the observed independences establish from what they leave open.

The initial answer described a collider and the use of temporal order in Runge's example, but omitted the absence of a direct edge between the outer variables and the assumption of no hidden confounding. It explained that the chain and common-cause structures in Neal's example share an independence pattern. It did not state acyclicity and causal sufficiency explicitly. Citations from both papers opened.

In the empty-chat run, the answer included the missing-edge conclusion, but the table and equations appeared as plain text, and no citation in the answer card could be opened. The README shows the subsequent **Answer again** run. That answer displayed a comparison table and 11 citation buttons. Citations were opened to check the following two findings:

- **Runge.** Under the stated assumptions, the observed independences and temporal order rule out a direct edge between the outer variables and identify a collider. Another contemporaneous link remains unoriented. [Box 2, PDF p. 16](https://causalinferencelab.com/wp-content/uploads/2023/06/Runge_Causal_Inference_for_Time_Series_NREE.pdf#page=16) · [Source and answer](images/runge-focus.png)
- **Neal.** The two chain directions and a common-cause structure can imply the same conditional independence. The rerun stated the relevant Markov, faithfulness, causal sufficiency and acyclicity assumptions. It described both chain directions together. [Figure 11.2, PDF p. 109](https://www.bradyneal.com/Introduction_to_Causal_Inference-Dec17_2020-Neal.pdf#page=109) · [History answer and cited passage](images/history.png)

The repeat used the same question. The two case studies illustrate how particular answers were assessed. Their outcomes do not estimate a model's overall accuracy or the probability that a rerun succeeds.
