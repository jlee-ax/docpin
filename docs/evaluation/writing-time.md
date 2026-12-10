# Drafting and review time on GPT‑5.5

Two September 2026 development builds used the same [OptDist](https://arxiv.org/abs/2408.08585v1) question, 19 source items and four visual reading records. The change affected how evidence for each premise was presented to the writing model. Both builds used Pi 0.80.6 and GPT‑5.5, with high reasoning effort for drafting and independent semantic review.

| Elapsed time for drafting and review | Run 1 | Run 2 | Mean |
| --- | ---: | ---: | ---: |
| Before | 340.0 s | 356.9 s | 348.5 s |
| After | 231.7 s | 281.5 s | 256.6 s |

All four answers passed the first independent review and equation-rendering check. For this question, mean drafting and review time fell by 26.4%. Evidence preparation in the changed build took a further 48.6 seconds, outside the timed interval. An earlier 251.1-second baseline run was excluded because its test installation lacked KaTeX.

There were two timed runs per condition. Provider caching and queue delays were uncontrolled. This comparison measures the drafting and review phase for one question with evidence already available. It does not establish end-to-end latency, an accuracy difference or a ranking of models. [Individual timings and exclusion record](records/gpt55-comparison.json)
