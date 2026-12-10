<h1 align="center"><img src="plugins/docpin/assets/docpin-brand.png" width="44" height="44" alt=""> DocPin</h1>

<p align="center">
  <a href="#evaluation"><img src="docs/images/badges/evidence.png" width="290" height="55" alt="Evidence: Source-grounded derivations"></a>
  <a href="#preserving-an-answer-and-reusing-its-evidence"><img src="docs/images/badges/history.png" width="256" height="55" alt="History: Cross-paper provenance"></a>
  <br />
  <a href="#installation"><img src="docs/images/badges/codex.png" width="95" height="24" alt="Codex plugin"></a>
  <a href="https://pi.dev/"><img src="docs/images/badges/pi.png" width="79" height="24" alt="Pi runtime"></a>
  <a href="LICENSE"><img src="docs/images/badges/license.png" width="165" height="24" alt="Source-Available License"></a>
  <a href="#installation"><img src="docs/images/badges/windows.png" width="98" height="24" alt="Windows x64"></a>
  <a href="#installation"><img src="docs/images/badges/macos.png" width="145" height="24" alt="macOS · Apple silicon"></a>
</p>

<p align="center"><strong>English</strong> · <a href="README.ko.md" lang="ko">한국어</a></p>

DocPin builds a research plan around your question and uses it to guide the search for evidence and the reasoning that follows.<br />
You can distinguish the findings a paper reports from the conclusions you can draw from its evidence.

<h3 align="center">Contents</h3>

<p align="center">
  <a href="#installation">Installation</a><br />
  <a href="#data-handling">Data handling</a><br />
  <a href="#features">Features</a><br />
  <a href="#architecture">Architecture</a><br />
  <a href="#evaluation">Evaluation</a><br />
  <a href="#faq">FAQ</a><br />
  <a href="#terms-of-use">Terms of use</a>
</p>

<picture>
  <source media="(prefers-reduced-motion: reduce) and (prefers-color-scheme: dark)" srcset="docs/images/research-workspace-dark.png">
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/images/research-workspace.png">
  <source type="image/avif" srcset="docs/media/docpin-overview-1600-loop-e8d74ab2f68c.avif">
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/research-workspace-dark.png">
  <img src="docs/images/research-workspace.png" width="800" alt="DocPin overview showing a research question, its sources and the answer">
</picture>

<sub>[Open the overview animation (58 s)](docs/media/docpin-overview-1600-loop-e8d74ab2f68c.avif?raw=1) · [How the overview was made](docs/SCREENSHOTS.md#animated-overview)</sub>

1. DocPin is a research agent for analyzing papers in PDF format. It runs as a Codex plugin. For each question, it identifies the premises to establish and the deductions that depend on them. It traces each premise to the current document or, when needed, to an external source. Concepts and relationships identified along the way can inform subsequent research.
2. With a **lightweight language model**, DocPin can work through calculations a paper omits and identify the conditions under which a result holds. It requires no separate embedding model or local GPU. The research harness keeps the source material fixed while the answer is drafted and independently reviewed. The review assesses both the reasoning and whether the answer addresses the question in full. **Pi**, the model runtime, calls the selected model through your linked OpenAI account. The default is GPT‑6 Luna. You can change the model and set reasoning effort separately for each role. [GPT‑5.5 and GPT‑6 Luna evaluation records](#evaluation)
3. **Quick** answers questions about the document you are reading, locates passages and edits annotations on request. **Evidence** investigates the premises of a research question and establishes what they allow you to explain or calculate. **History** follows concepts and relationships from earlier work to find the original sources and bring their evidence to bear on a new question.

### What you can use DocPin for

- Select a difficult passage and ask what a term means or how the author's argument works.
- Compare how researchers define the same concept and which assumptions they make.
- Apply a published method under different conditions and examine which conclusions still hold and which assumptions need further evidence.

## Installation

DocPin runs on **Apple silicon Macs and Windows x64**.

**<img src="docs/images/badges/step-register.png" width="43" height="22" alt="Step 1"> Register the plugin** → **<img src="docs/images/badges/step-launch.png" width="43" height="22" alt="Step 2"> Install and open DocPin**

<details open>
<summary><img src="docs/images/badges/step-register.png" width="43" height="22" alt="Step 1"> Register the Codex plugin</summary>

[Download the ChatGPT desktop app](https://chatgpt.com/download/) · [Install the Codex CLI](https://learn.chatgpt.com/docs/codex/cli)

Run these commands in Terminal on macOS or PowerShell on Windows.

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.45
codex plugin add docpin@docpin
```

</details>

**<img src="docs/images/badges/step-launch.png" width="43" height="22" alt="Step 2"> Install and open DocPin**

Enter the following request in a **Codex chat** in the ChatGPT desktop app.

```text
Install DocPin and open it.
```

- **Mac.** Codex starts the installation.
- **Windows.** Open the folder Codex shows you in File Explorer and double-click **DocPin Setup.cmd**. If File Explorer hides file extensions, the file appears as **DocPin Setup**.

<details open>
<summary>Docker Desktop and your OpenAI account</summary>

- If Docker is missing, setup asks for permission to install it and opens the official **Docker Desktop** installer. Review the terms and operating system permission prompts. If Windows needs to restart, setup resumes when you sign back in with the same Windows account. [Docker Desktop documentation](https://docs.docker.com/desktop/)
- If DocPin displays **Sign in to Pi**, connect the OpenAI account you want to use for model calls. This authorization is separate from your Codex sign-in. [About Pi](https://pi.dev/) · [Pi's guide to OpenAI account authorization](https://docs.pi.dev/latest/subscriptions#chatgpt-plan)

</details>

[Installation guide](docs/INSTALL.md) · [Troubleshooting](docs/TROUBLESHOOTING.md)

<details open>
<summary>Installation and update checks for 0.1.44</summary>

DocPin was installed on an Apple silicon Mac and a Windows x64 virtual machine, both initially without Docker. In the Windows test that required a restart to enable virtualization, setup resumed when the same user signed back in after administrator approval. On both systems, a port conflict that prevented the new version from starting triggered a rollback. The existing test PDFs, annotations and answers could be reopened. [Test conditions and results](docs/evaluation/installation.md)

</details>

## Data handling

| Operation | How DocPin handles the data |
| --- | --- |
| Research storage | The original PDFs, annotations, questions, answers and knowledge graph are stored in the local data directory. |
| Model inference | Drafting, independent review and background document analysis may send questions, passages, selections and page images to your selected OpenAI model through Pi. The service policies for your linked account govern retention and use of the material sent. |
| External literature search | DocPin sends search terms to search providers and retrieves documents from selected sites. Uploaded PDFs, document body text and selected passages are excluded from search requests. |
| Network access | DocPin supports a single user on a local machine. Keep the application, document parser and search service ports off the public internet. |

[Data flows and privacy](PRIVACY.md) · [Security policy](SECURITY.md)

After updating the plugin, update the installed DocPin app as well. Application updates preserve your research and settings. Removing the application leaves your research data on disk. Erasing it is a separate operation.

## Features

When answering a question, DocPin can check the domain of a variable in an equation, the conditions under which a table entry was measured, or the variables and groups represented by a plot's axes and legend. Open a reviewed citation to inspect the passage or figure used in the answer. For example, if a paper reports costs and success rates for two methods, you can supply a different cost assumption and ask where the methods become equally cost-effective.

When two papers rely on the same assumption, you can compare what each paper uses it to establish. DocPin examines relationships across the literature you have studied to identify which inferences require a given premise and which results a principle helps explain. The **Theoretical foundations** view brings these central concepts together with the theories and findings that depend on them.

### Choosing a research mode

<table>
  <thead>
    <tr>
      <th width="136">Mode</th>
      <th>When to use it</th>
      <th>What to check</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td><img src="docs/images/badges/mode-quick.png" width="22" height="22" align="middle" alt="">&nbsp;<strong>Quick</strong></td>
      <td>Clarify a concept as you read, locate a passage, or organize underlines and notes.</td>
      <td>If you plan to use an interpretation as a premise, use <strong>Evidence</strong> to have its source and reasoning independently reviewed.</td>
    </tr>
    <tr>
      <td><img src="docs/images/badges/mode-evidence.png" width="22" height="22" align="middle" alt="">&nbsp;<strong>Evidence</strong></td>
      <td>Combine evidence to derive a conclusion or test whether a result holds under different conditions.</td>
      <td>Distinguish facts reported in the source from conclusions that depend on an additional assumption or calculation.</td>
    </tr>
    <tr>
      <td><img src="docs/images/badges/mode-history.png" width="22" height="22" align="middle" alt="">&nbsp;<strong>History</strong></td>
      <td>Revisit related papers through concepts from earlier work, or compare the role of an assumption across studies.</td>
      <td>Graph connections help locate relevant sources. Check each paper's cited passages when assessing similarities and differences.</td>
    </tr>
  </tbody>
</table>

### DocPin in use

<table>
  <tbody>
    <tr>
      <td width="33%" valign="top">
        <strong>Quick</strong><br />
        <a href="docs/media/research-examples/01-Quick-Reading-Notes-Shorter-Transitions.gif"><img src="docs/media/research-examples/01-Quick-Reading-Notes-Shorter-Transitions.gif" alt="Locating a passage and saving a note on the selected text" width="100%"></a><br />
        <a href="docs/media/research-examples/01-Quick-Reading-Notes-Shorter-Transitions.gif"><img src="docs/images/badges/mode-quick.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>Ask about a document and edit annotations.</strong></a><br />
        Answers draw on the current document and recent conversation. Jump to a relevant passage, then add or edit underlines and notes yourself or ask the agent to do it.
      </td>
      <td width="33%" valign="top">
        <strong>Evidence</strong><br />
        <a href="docs/media/research-examples/02-Evidence-Simulator-Follow-Up.gif"><img src="docs/media/research-examples/02-Evidence-Simulator-Follow-Up.gif" alt="A threshold derived from reported measurements, with the calculation shown" width="100%"></a><br />
        <a href="docs/media/research-examples/02-Evidence-Simulator-Follow-Up.gif"><img src="docs/images/badges/mode-evidence.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>Derive a result from source evidence.</strong></a><br />
        DocPin distinguishes premises established by the paper from assumptions you introduce. For a quantitative result, you can inspect the equations, measurements and intermediate calculations.
      </td>
      <td width="33%" valign="top">
        <strong>Evidence</strong><br />
        <a href="docs/media/research-examples/03-Evidence-Neal-Positivity.gif"><img src="docs/media/research-examples/03-Evidence-Neal-Positivity.gif" alt="A selected equation, the conditions it requires and a suggested follow-up" width="100%"></a><br />
        <a href="docs/media/research-examples/03-Evidence-Neal-Positivity.gif"><img src="docs/images/badges/mode-evidence.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>Check when a conclusion holds.</strong></a><br />
        Examine the assumptions a derivation requires against the source. Select a region of the PDF to investigate an equation or figure, then pursue an open issue with a suggested follow-up question when one is available.
      </td>
    </tr>
    <tr>
      <td width="33%" valign="top">
        <strong>History</strong><br />
        <a href="docs/media/research-examples/04-History-Replay-Provenance.gif"><img src="docs/media/research-examples/04-History-Replay-Provenance.gif" alt="Opening the source passage for a relationship in the knowledge graph" width="100%"></a><br />
        <a href="docs/media/research-examples/04-History-Replay-Provenance.gif"><img src="docs/images/badges/mode-history.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>Trace a relationship to its source.</strong></a><br />
        Explore links among concepts, methods and findings in the knowledge graph, then open the passages cited when a relationship was recorded.
      </td>
      <td width="33%" valign="top">
        <strong>History</strong><br />
        <a href="docs/media/research-examples/05-History-One-Shot-and-Replay.gif"><img src="docs/media/research-examples/05-History-One-Shot-and-Replay.gif" alt="A comparison of experimental conditions across papers alongside the cited table" width="100%"></a><br />
        <a href="docs/media/research-examples/05-History-One-Shot-and-Replay.gif"><img src="docs/images/badges/mode-history.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>Compare evidence across papers.</strong></a><br />
        Examine premises, methods and results side by side. Citations from each paper show where findings agree and where an interpretation depends on the conditions of a particular study.
      </td>
      <td width="33%" valign="top">
        <strong>History</strong><br />
        <a href="docs/media/research-examples/06-History-Local-to-Shared-v3.gif"><img src="docs/media/research-examples/06-History-Local-to-Shared-v3.gif" alt="A theoretical foundation reclassified from Local to Shared, with the source evidence" width="100%"></a><br />
        <a href="docs/media/research-examples/06-History-Local-to-Shared-v3.gif"><img src="docs/images/badges/mode-history.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>Rank and reassess theoretical foundations.</strong></a><br />
        Premises needed to reach a conclusion take priority over principles used to explain it. Within the same role, concepts with distinct, source-supported uses (<code>Shared</code>) rank first. Reassessment can change a concept's classification and rank.
      </td>
    </tr>
  </tbody>
</table>

## Architecture

### What a citation supports and how a derivation is checked

<img src="docs/images/badges/mode-evidence.png" width="20" height="20" align="middle" alt="">&nbsp;<strong>Evidence</strong> records the premises each deduction requires. Suppose you use participant counts from a paper to calculate a new proportion. You can copy every count correctly and still get the wrong result by choosing the wrong denominator. If some premises cannot be established, DocPin records that limitation and separately evaluates what follows from the evidence available.

[![Evidence workflow and the conditions for citing an earlier premise in a later deduction](docs/images/evidence-method.png)](docs/images/evidence-method.svg)

*Figure 1. The upper panel follows a question from source investigation through drafting and independent review. The lower panel shows when a citation for an earlier premise can also appear beside a later deduction.*

**Pi** handles model calls and sessions. **DocPin** assigns inputs and tool permissions by role and fixes the source material and its version for the duration of drafting and review. The semantic review examines whether the answer reflects the sources and addresses the question. A separate mathematical and scientific review examines whether the stated conditions and intermediate steps justify the conclusion. Each review record is bound to SHA-256 hashes of the answer text and review inputs. A revised answer undergoes fresh review against the same sources.

A citation can carry forward to a later conclusion only if passage-level review has established that the passage supports **the premise being reused**. DocPin checks whether the semantic and mathematical reviews trace the deduction back to the same premise and which part of the written answer contains the reviewed steps. A citation next to a calculated result can therefore identify the source of its inputs. Code verifies the source and answer bindings. The model judges the validity of the inference.

- <img src="docs/images/badges/mode-quick.png" width="20" height="20" align="middle" alt="">&nbsp;<strong>Quick.</strong> Quick answers directly from the current document and recent conversation, retrieving page text when more context is needed. Annotation edits refer to a verified text span or annotation ID and check the document and annotation versions before applying changes. Quick answers do not undergo the independent Evidence review.

### Preserving an answer and reusing its evidence

DocPin saves the answer and its review record before sending them to the server. To resume interrupted work, it checks the request, source version and execution settings. If only the delivery acknowledgment is missing, it resends the saved answer and checks the request ID, status and stored text returned by the server. You can read an accepted answer while the knowledge graph is still updating.

[![Answer delivery and the separate path for adding reviewed knowledge to the graph](docs/images/evidence-execution-continuity.png)](docs/images/evidence-execution-continuity.svg)

*Figure 2. When the server saves an answer eligible for further analysis, it also records that work for later processing. A delay or failure in graph enrichment leaves the saved answer intact.*

- <img src="docs/images/badges/mode-history.png" width="20" height="20" align="middle" alt="">&nbsp;<strong>History.</strong> History extracts concepts and relationships from each PDF independently of individual questions. Once analysis of that document version is complete, passages cited in reviewed Evidence answers can enrich the graph.
  - **Candidate selection.** DocPin queries SQLite for active documents and nodes with references to the current source versions. The model compares concept names, aliases and summaries to narrow the set of papers and select node pairs to examine for equivalence or a relationship such as use or extension.
  - **Relationship assessment.** DocPin retrieves the relevant passages from both document versions to determine whether the nodes represent the same concept or have a relationship with a specific type and direction. Following independent review, equivalent nodes are merged and accepted relationships are recorded as directed edges. SQLite stores the document ID, analysis version and source item ID for each side.
  - **Retrieval for a new question.** Substring matches against concept names, aliases and summaries identify starting nodes. Graph expansion returns those nodes first, followed by other nodes within four hops, ranked by personalized PageRank. Even a concept listed under **Theoretical foundations** must be traced to source material retrieved for the current request. Cross-paper comparisons undergo independent review against the sources on both sides.

  > <sub>Retrieval starts with matching terms and follows nearby graph connections. A paper that treats the same topic in different terms can be missed if no connecting path falls within the search radius.</sub>

[Research planning and premise dependencies](plugins/docpin/app/extensions/evidence-obligation-graph.js) · [Evidence execution](plugins/docpin/app/scripts/pi_evidence_answer.mjs) · [Answer and citation review](plugins/docpin/app/extensions/answer-quality.js) · [Quick document retrieval](plugins/docpin/app/extensions/quick-reader.js) · [History source retrieval](plugins/docpin/app/extensions/history-mode.js)

## Evaluation

The Evidence and History archive contains **1,031 requests** with **477 distinct question wordings**. For 243 answers, the document versions used to write the answers were available for comparison. In **242 of those 243 answers (99.6%)**, every document citation could be traced to a source passage and page.

From those 242 answers, one citation was selected for each of 36 distinct questions and compared with the statement it accompanied. **13 of the 36 passages (36.1%)** directly supported the statement. **20 (55.6%)** supplied an input to a calculation or a premise needed for the inference. For five questions in the same sample, a numerical result was independently recalculated. Four matched the answer. [Evaluation scope and individual findings](docs/evaluation/citation-audit.md)

The first case tests a calculation the authors left implicit. The second tests which causal directions two studies can identify under a shared set of assumptions. The screenshots show the actual answers to questions posed in Korean.

<table>
  <thead>
    <tr>
      <th width="50%" align="left" valign="top">Evidence · Does the average loss gap persist if the run stops partway through a cycle?</th>
      <th width="50%" align="left" valign="top">History · Which causal directions can be identified in the two studies?</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td width="50%" align="left" valign="top"><a href="docs/evaluation/images/evidence-focus.png"><img src="docs/evaluation/images/evidence-focus.png" width="100%" alt="① The paper&#x27;s three-step lower bound, ② the answer&#x27;s calculation for one or two remaining steps, and ③ the boundary case C = 2"></a></td>
      <td width="50%" align="left" valign="top"><a href="docs/evaluation/images/history-focus.png"><img src="docs/evaluation/images/history-focus.png" width="100%" alt="① Neal&#x27;s cited passage, ② the structure identified in Runge&#x27;s example, and ③ the limit on identification in Neal&#x27;s figure"></a></td>
    </tr>
    <tr>
      <td width="50%" align="left" valign="top"><strong>① The published bound.</strong> The paper gives 2C − 4 as a lower bound on the gap between Adam’s cumulative loss and that of the best fixed decision over a three-step cycle. Here C is the loss coefficient at the first step.</td>
      <td width="50%" align="left" valign="top"><strong>① Shared premises.</strong> Both studies use the causal Markov and faithfulness assumptions to reason about causal structure from observed independences.</td>
    </tr>
    <tr>
      <td width="50%" align="left" valign="top"><strong>② The additional calculation.</strong> With one step left over, the loss gap for that step is exactly 2C. With two steps left over, their combined gap is strictly greater than 2C − 2. Both results agreed with an independent calculation.</td>
      <td width="50%" align="left" valign="top"><strong>② What Runge's example identifies.</strong> Assuming no hidden confounding, the answer on rerun used independence and temporal order to rule out a direct edge between the two outer variables and identify a collider at the middle variable. <a href="docs/evaluation/images/runge-focus.png">Box 2 and the answer</a></td>
    </tr>
    <tr>
      <td width="50%" align="left" valign="top"><strong>③ What the bound establishes.</strong> For C &gt; 2, the long-run average loss gap has a positive lower bound. At C = 2, this bound alone does not settle convergence.</td>
      <td width="50%" align="left" valign="top"><strong>③ What Neal's example leaves open.</strong> A chain and a common-cause structure imply the same conditional independence. The answer correctly explained why that information alone cannot distinguish them, consistent with Figure 11.2.</td>
    </tr>
    <tr>
      <td width="50%" align="left" valign="top"><a href="docs/evaluation/research-cases.md#evidence">Proof excerpt (pp. 10–11), rerun and calculation</a> · <a href="docs/evaluation/images/evidence.png">Full screenshot</a></td>
      <td width="50%" align="left" valign="top"><a href="docs/evaluation/research-cases.md#history">Source comparison and rerun</a> · <a href="docs/evaluation/images/history.png">Full screenshot</a></td>
    </tr>
  </tbody>
</table>

> <sub>Both cases were run on DocPin 0.1.43 with GPT‑6 Luna. [Run conditions](docs/evaluation/research-cases.md#run-conditions) · [Assessment criteria](docs/evaluation/research-cases.md#assessment-criteria) · [GPT‑5.5 drafting and review times](docs/evaluation/writing-time.md)</sub>

## FAQ

<img src="docs/images/badges/faq-q.png" width="22" height="22" alt="Question"> **Can I use my existing OpenAI account? Do I need an API key?**<br />
<img src="docs/images/badges/faq-a.png" width="22" height="22" alt="Answer"> If your account has access to a Codex model, you can connect it to Pi without a separate API key. Your account's usage limits apply. In **Model settings**, choose a model and check that your account can connect to it.

<img src="docs/images/badges/faq-q.png" width="22" height="22" alt="Question"> **I opened my first PDF and only Quick is available. When can I use Evidence and History?**<br />
<img src="docs/images/badges/faq-a.png" width="22" height="22" alt="Answer"> Evidence becomes available once the PDF's text, tables and figures have been processed. History becomes available once independently reviewed concepts and relationships have been added to the current project's knowledge graph.

<img src="docs/images/badges/faq-q.png" width="22" height="22" alt="Question"> **Can I keep the papers and knowledge graphs for different projects separate?**<br />
<img src="docs/images/badges/faq-a.png" width="22" height="22" alt="Answer"> Choose **Research Vault → New research** to save your current project and open an empty workspace. Reopen a saved project to pick up with its papers and graph.

<img src="docs/images/badges/faq-q.png" width="22" height="22" alt="Question"> **If I sign in on another computer, will my research be there?**<br />
<img src="docs/images/badges/faq-a.png" width="22" height="22" alt="Answer"> Research is stored on the device. Export a `.docpin` file from **Research Vault**, then use **Import** in DocPin on the other computer. To use a model there, connect your account on that computer as well.

## Terms of use

DocPin's [**Source-Available License 1.0**](LICENSE) permits personal, research and internal organizational use, including private modifications. Except where the license expressly provides otherwise, redistribution, sale and hosting for third parties require separate written permission from the copyright holder.

### Third-party components

Software bundled with DocPin or downloaded during installation is subject to the respective projects' licenses.

| Component | Role in DocPin | Distribution |
| --- | --- | --- |
| PDF.js | Displays the original PDF in the browser | Bundled with the plugin |
| KaTeX | Renders equations in answers | Bundled with the plugin |
| Pi | Calls language models through your linked OpenAI account | Downloaded as an npm package during setup |
| Docling Serve | Extracts document structure, including text and tables | Downloaded as a container image during setup |
| SearXNG | Searches for external literature and sources | Downloaded as a container image during setup |

[Full third-party notices and licenses](THIRD_PARTY_NOTICES.md)

[Releases](https://github.com/jlee-ax/docpin/releases) · [Changelog](CHANGELOG.md) · [Report an issue](https://github.com/jlee-ax/docpin/issues) · [Security policy](SECURITY.md)
