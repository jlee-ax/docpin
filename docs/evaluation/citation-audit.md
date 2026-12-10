# Citation traceability, passage support and numerical checks

<p align="center"><a href="../../README.md">DocPin</a> · <strong>English</strong> · <a href="citation-audit.ko.md" lang="ko">한국어</a> · <a href="citation-audit.zh-CN.md" lang="zh-CN">简体中文</a> · <a href="citation-audit.ja.md" lang="ja">日本語</a></p>

The archive covers Evidence and History requests retained through December 10, 2026 (UTC), including development runs and repeats. Counts of distinct questions use normalized text and whitespace. Similar questions with different wording can count separately. Multiple requests with the same wording can have different contexts. The archive spans more than a single controlled test configuration.

## Locating a citation

| Archive or check | Evidence | History | Total |
| --- | ---: | ---: | ---: |
| Requests | 906 | 125 | 1,031 |
| Distinct question wordings | 387 | 90 | 477 |
| Completed requests with matching answer text in chat and the processing record | 779 | 114 | 893 |
| Answers with local document citation IDs | 667 | 98 | 765 |
| Answers with the required document versions available for every local citation | 218 | 25 | 243 |
| Answers in which every local citation matched a source item and page | 217 | 25 | 242 |

A citation here is a unique source item cited from one document in one answer. Repeated mentions count once. Across 20 document versions, 1,380 of 1,381 such citations could be located. One item lacked page information. Of the 765 answers with local citations, 522 lacked at least one required document version or the information needed to identify it. External web citations and click behavior were outside this check. [Archive counts](records/archive-audit.json)

## What a cited passage supports

The 242 fully traceable answers contained 137 distinct Evidence question wordings and 16 History wordings when grouped by mode. A fixed hash order selected 24 Evidence and 12 History questions, then one run and one citation per question. The sample covered 12 document IDs. A reader compared each selected passage with the statement it accompanied, consulting the page image for three equations with empty extracted text. Neither sampling nor grading used DocPin's own review decisions.

In the table, **Direct** means the passage explicitly supports the central statement. **Premise** means it supplies an input, condition or part of the explanation. **Unresolved** means the selected passage contains too little information to verify the statement. Other citations in the same answer may supply additional evidence. The sampling was stratified by mode rather than proportional to traffic. These judgments apply to the selected citations. [Recorded grades and sample bindings](records/sample-decisions.json)

| Sample | Support | What the selected passage establishes |
| --- | --- | --- |
| E01 | Direct | Recorded branches are replayed to evaluate a policy, which is then fed back into online exploration. |
| E02 | Premise | The passage specifies a larger batch, dynamic masking and removal of next-sentence prediction. It does not explain the roles of all three losses. |
| E03 | Direct | The reported increase in standard error and instability of estimates as correlation approaches one agree with the passage. |
| E04 | Premise | The zero initialization and moment updates are given. The estimator's expectation under stationarity requires a derivation. |
| E05 | Direct | The component names and the use of relation embeddings in place of entity embeddings agree. A separate term in the answer is not defined here. |
| E06 | Premise | The value 9.5 is one plotted measurement. The contribution attributed to optimization requires aggregation across tasks. |
| E07 | Premise | The passage explains why a categorical variable is represented by multiple predictors. It covers only part of the regression procedure. |
| E08 | Direct | The selected equation applies argmax and one-hot encoding to log selection scores plus noise. |
| E09 | Premise | The order of moment updates and bias correction is specified. Setting the stabilization constant to zero is an additional condition. |
| E10 | Premise | The passage establishes the number and scope of the items surveyed. Other figures and tables discussed in the answer fall outside it. |
| E11 | Premise | Learned relational rules can be applied to new entities. The comparison with another study requires additional evidence. |
| E12 | Premise | The passage reports a failure to converge for a particular optimization method under stochastic regularization. The scope of the cost comparison is an interpretation. |
| E13 | Premise | The base model and a simplified component are named. The entire training objective cannot be established from this passage. |
| E14 | Premise | The algorithm specifies initial values and updates. The condition for unbiasedness in expectation requires further algebra. |
| E15 | Direct | Reordering the outcomes of saved branches permits offline evaluation of candidate policies. |
| E16 | Premise | The source gives the least-squares objective. The answer derives the closed-form slope and intercept from it. |
| E17 | Unresolved | A general definition of moment estimation does not establish the binomial construction or the example in which both residuals vanish. |
| E18 | Premise | The source specifies a weighted sum of past squared gradients. Linear variation over time and the resulting lag require additional assumptions. |
| E19 | Premise | The same weighted sum is the starting point. The change point for the moment and the subsequent expression are additional steps. |
| E20 | Premise | The use of hard labels in cross-entropy is explicit. The soft labels and logit parameterization used in differentiation are not given here. |
| E21 | Premise | The passage recommends inspecting distributions and residuals. It does not cover the other regression methods discussed. |
| E22 | Direct | The three-domain average, model, harness and test conditions agree with the cited experiment. |
| E23 | Direct | Learning relation patterns, injecting them at inference time, applying them to new entities and the computational benefit are described. |
| E24 | Unresolved | The passage introduces standardized coefficients but gives neither their values nor the prediction equation in the original units. |
| H01 | Direct | Both orientations of the contemporaneous link remain in the same equivalence class. |
| H02 | Premise | Replay must preserve parent–child order in the recorded tree. The guarantee claimed for new tasks is an interpretation. |
| H03 | Direct | The example identifies a collider and leaves another contemporaneous link unoriented. |
| H04 | Direct | The observed independences, collider and two remaining orientations appear in the same example. |
| H05 | Direct | The source definition describes inferring a causal graph from observational or interventional data and structural assumptions. |
| H06 | Direct | The cited passage for the paper in the comparison table describes marginalizing over documents at each token and using beam decoding. |
| H07 | Premise | The source discusses the first two moments and bias from zero initialization. The full expression with the correction denominator is absent. |
| H08 | Direct | The example identifies a collider yet leaves the direction of a contemporaneous link open. |
| H09 | Premise | Initial values and update equations are given. The effect of the first correction step and the sum of the weights follow by derivation. |
| H10 | Premise | Document marginalization at each token is explicit. The connection to representation fusion in another model requires additional evidence. |
| H11 | Unresolved | The passage explains why parameters are scaled up. It specifies neither the number of experts per token nor the conditions for fixed compute. |
| H12 | Premise | The source specifies one expert per token. The computational cost of doubling the number of experts depends on additional conditions. |

## Recalculating numerical results

Five questions in the sample had identifiable inputs and expected numerical outputs. The values were recomputed from the source tables or equations under the conditions of each question, then compared with the saved answer.

| Sample | Recalculation |
| --- | --- |
| E06 | The answer correctly ranked optimization first but used 35.7% from another row for the coding baseline. Using the published value of 38.1% gives a total weighted gain of 434.7 and an optimization share of 234/434.7 ≈ **53.8%**, compared with approximately **50%** in the answer. |
| E09 | For gradients 2 and −2 and an initial parameter of 1, the two updates gave 0.9 and approximately 0.9052632. The moments, bias-corrected values and parameters matched. |
| E20 | Central differences for the two losses gave first-candidate logit gradients of approximately −0.697 and −0.431. Both agreed with the derivatives and the local direction of change in selection probability. |
| E22 | Removing composition gave the smallest reduction, 1.6 points. The difference from removing scoping was 1.3 points. Both matched. |
| H02 | The single-request score was 26.3%. The interactive score was 33.3%, a difference of 7.0 percentage points. Both matched. |

[Recalculation with the recorded inputs](records/check_numeric.py)
