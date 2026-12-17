<h1 align="center"><img src="plugins/docpin/assets/docpin-brand.png" width="44" height="44" alt=""> DocPin</h1>

<p align="center">
  <a href="#evaluation"><img src="docs/images/badges/evidence.png" width="290" height="55" alt="Evidence: Source-grounded derivations"></a>
  <a href="#preserving-an-answer-and-reusing-its-evidence"><img src="docs/images/badges/history.png" width="256" height="55" alt="History: Cross-paper provenance"></a>
  <br />
  <a href="#installation"><img src="docs/images/badges/codex.png" width="95" height="24" alt="Codex plugin"></a>
  <a href="https://pi.dev/"><img src="docs/images/badges/pi.png" width="79" height="24" alt="Pi runtime"></a>
  <a href="docs/license.md"><img src="docs/images/badges/license.png" width="165" height="24" alt="Source-Available License"></a>
  <a href="#installation"><img src="docs/images/badges/windows.png" width="98" height="24" alt="Windows x64"></a>
  <a href="#installation"><img src="docs/images/badges/macos.png" width="145" height="24" alt="macOS · Apple silicon"></a>
</p>

<p align="center"><strong>English</strong> · <a href="README.ko.md" lang="ko">한국어</a> · <a href="README.zh-CN.md" lang="zh-CN">简体中文</a> · <a href="README.ja.md" lang="ja">日本語</a></p>

<p align="center">
  DocPin builds a research plan for each question, starting with the evidence it needs from the literature.<br />
  Its answers distinguish what the authors report from what DocPin infers.
</p>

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

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce) and (prefers-color-scheme: dark)" srcset="docs/images/research-workspace-dark.png">
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/images/research-workspace.png">
    <source type="image/avif" srcset="docs/media/docpin-overview-1600-loop-e8d74ab2f68c.avif">
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/research-workspace-dark.png">
    <img src="docs/images/research-workspace.png" width="800" alt="DocPin overview showing a research question, its sources and the answer">
  </picture>
</p>

<sub>[Open the overview animation (58 s)](docs/media/docpin-overview-1600-loop-e8d74ab2f68c.avif?raw=1) · [How the overview was made](docs/SCREENSHOTS.md#animated-overview)</sub>

1. DocPin is a Codex plugin for research with PDF documents. For each question, the agent identifies the premises a conclusion depends on and looks for evidence in the current document or, when needed, in external sources. Concepts and relationships established in this work can guide later research.
2. With a **lightweight language model**, DocPin can work through calculations a paper omits and identify the conditions under which a result holds. It requires no separate embedding model or local GPU. DocPin’s research harness keeps the source material fixed during drafting and review. In a separate review, the model checks whether the evidence supports the reasoning and how fully the answer addresses the question. DocPin uses **Pi**, its model runtime, to access the model you select through your linked OpenAI account. New installations default to GPT‑6 Luna. You can change the model and adjust reasoning effort for each role. [GPT‑5.5 and GPT‑6 Luna evaluation records](#evaluation)
3. **Quick** answers questions about the document you are reading, locates passages and edits annotations on request. **Evidence** checks the premises needed to answer your question against the original sources, then works out what follows from those premises. **History** uses concepts and relationships from earlier work to find relevant papers and consults the original passages for each new question.

### What you can use DocPin for

- Select a difficult passage and ask what a term means or how the author's argument works.
- Compare how researchers define the same concept and which assumptions they make.
- Apply a published method under different conditions and examine which conclusions still hold and which assumptions need further evidence.

## Installation

DocPin runs on **Macs with Apple silicon and x64 Windows PCs**. These instructions use [v0.1.50](https://github.com/jlee-ax/docpin/releases/tag/v0.1.50). See the [changelog](CHANGELOG.md) for changes between versions.

**<img src="docs/images/badges/step-register.png" width="43" height="22" alt="Step 1"> Register the plugin** → **<img src="docs/images/badges/step-launch.png" width="43" height="22" alt="Step 2"> Install and open DocPin**

<details open>
<summary><img src="docs/images/badges/step-register.png" width="43" height="22" alt="Step 1"> Register the Codex plugin</summary>

[Download the ChatGPT desktop app](https://chatgpt.com/download/) · [Install the Codex CLI](https://learn.chatgpt.com/docs/codex/cli)

Run these commands in Terminal on macOS or PowerShell on Windows.

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.50
codex plugin add docpin@docpin
```

<sub>If you registered the plugin with a version tag, [switch to the stable channel](docs/MANAGEMENT.md) once to enable automatic plugin updates.</sub>

</details>

**<img src="docs/images/badges/step-launch.png" width="43" height="22" alt="Step 2"> Install and open DocPin**

In the ChatGPT desktop app, open a **Codex chat** and enter the following request.

```text
Install DocPin and open it.
```

- **Mac.** Codex starts the installation.
- **Windows.** In File Explorer, open the folder indicated by Codex. Double-click **DocPin Setup.cmd**. If file extensions are hidden, look for **DocPin Setup**.

<details open>
<summary>Docker Desktop and your OpenAI account</summary>

- If Docker is missing, DocPin asks for your permission before opening the official **Docker Desktop** installer. Review Docker’s terms and respond to any system permission prompts. If Windows needs to restart during setup, sign back in to the same Windows account. Setup resumes automatically. [Docker Desktop documentation](https://docs.docker.com/desktop/)
- If DocPin displays **Sign in to Pi**, connect the OpenAI account you want to use for model calls. This authorization is separate from your Codex sign-in. [About Pi](https://pi.dev/) · [Pi's guide to OpenAI account authorization](https://docs.pi.dev/latest/subscriptions#chatgpt-plan)

</details>

Starting with DocPin 0.1.50, you can enable **Automatically update** once to install new stable releases without approving each update. DocPin checks for ongoing research and waits until the app is idle before installing and restarting.

With **Notify me when updates are available**, DocPin checks for updates automatically and lets you choose when to install them. With **Manual updates**, the default, DocPin checks only when you ask.

<sub>The **Automatically update** option has been tested on Macs with Apple silicon and x64 Windows PCs. It is available when DocPin is connected to `stable`.</sub>

<table align="center">
  <thead>
    <tr><th align="center">Automatic Update Settings</th></tr>
  </thead>
  <tbody>
    <tr>
      <td align="center">
        <a href="docs/images/automatic-update-settings.png"><img src="docs/images/automatic-update-settings.png" width="472" alt="DocPin 0.1.50 with Automatically update selected and release details expanded for the 0.1.51 test build" title="The 0.1.51 build shown here was used to test updates."></a>
      </td>
    </tr>
  </tbody>
</table>

[Installation guide](docs/INSTALL.md) · [Set up updates](docs/MANAGEMENT.md#stable-updates) · [Troubleshooting](docs/TROUBLESHOOTING.md) · [Installation and recovery test results](docs/evaluation/installation.md)

## Data handling

| Operation | How DocPin handles the data |
| --- | --- |
| Research storage | The original PDFs, annotations, questions, answers and knowledge graph are stored in the local data directory. |
| Model inference | During drafting, independent review or background analysis, DocPin may send questions, document passages, selected content and page images to your chosen OpenAI model through Pi. The policies for your linked account govern how the material is used and retained. |
| External literature search | DocPin sends search terms to search providers and retrieves documents from selected sites. Uploaded PDFs, document body text and selected passages are excluded from search requests. |
| Data retention | Your research data and settings remain on your computer after you uninstall the app. |

The [privacy policy](PRIVACY.md) describes which data DocPin sends to external services. To report a vulnerability, follow the [security policy](SECURITY.md).

## Features

DocPin can check a variable’s domain in an equation, the conditions under which a value in a table was measured, or what the axes and legend of a plot represent. Open a reviewed citation to inspect the passage or figure used in the answer. If a paper reports costs and success rates for two methods, you can change a cost assumption and ask DocPin to calculate the break-even point.

When two papers rely on the same assumption, you can compare what each paper uses it to establish. DocPin tracks these relationships across the literature you have studied. The **Theoretical foundations** view shows which premises a study’s conclusions depend on and which principles help explain its findings.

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
      <td>Clarify a concept, find a passage, or underline text and edit notes as you read.</td>
      <td>Before using an interpretation as a premise, switch to <strong>Evidence</strong> to check it against the source and have the reasoning independently reviewed.</td>
    </tr>
    <tr>
      <td><img src="docs/images/badges/mode-evidence.png" width="22" height="22" align="middle" alt="">&nbsp;<strong>Evidence</strong></td>
      <td>Combine evidence to derive a conclusion or test whether a result holds under different conditions.</td>
      <td>Distinguish facts reported in the source from conclusions that depend on an additional assumption or calculation.</td>
    </tr>
    <tr>
      <td><img src="docs/images/badges/mode-history.png" width="22" height="22" align="middle" alt="">&nbsp;<strong>History</strong></td>
      <td>Revisit related papers through concepts from earlier work, or compare the role of an assumption across studies.</td>
      <td>Graph connections help locate relevant sources. Follow the citations in the answer to see what each paper says about the comparison.</td>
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
        Answers draw on the current document and recent conversation. Jump to a relevant passage. You can underline it or edit a note directly, or ask Quick to make the change.
      </td>
      <td width="33%" valign="top">
        <strong>Evidence</strong><br />
        <a href="docs/media/research-examples/02-Evidence-Simulator-Follow-Up.gif"><img src="docs/media/research-examples/02-Evidence-Simulator-Follow-Up.gif" alt="A threshold derived from reported measurements, with the calculation shown" width="100%"></a><br />
        <a href="docs/media/research-examples/02-Evidence-Simulator-Follow-Up.gif"><img src="docs/images/badges/mode-evidence.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>Derive a new result from published findings.</strong></a><br />
        DocPin distinguishes premises established by the paper from assumptions you introduce. For a quantitative result, you can inspect the equations, measurements and intermediate calculations.
      </td>
      <td width="33%" valign="top">
        <strong>Evidence</strong><br />
        <a href="docs/media/research-examples/03-Evidence-Neal-Positivity.gif"><img src="docs/media/research-examples/03-Evidence-Neal-Positivity.gif" alt="A selected equation, the conditions it requires and a suggested follow-up" width="100%"></a><br />
        <a href="docs/media/research-examples/03-Evidence-Neal-Positivity.gif"><img src="docs/images/badges/mode-evidence.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>Check when a conclusion holds.</strong></a><br />
        Check the assumptions behind a derivation against the original text. Select an equation or figure in the PDF to investigate it. If DocPin suggests a follow-up question, select it to explore the remaining issue.
      </td>
    </tr>
    <tr>
      <td width="33%" valign="top">
        <strong>History</strong><br />
        <a href="docs/media/research-examples/04-History-Replay-Provenance.gif"><img src="docs/media/research-examples/04-History-Replay-Provenance.gif" alt="Opening the source passage for a relationship in the knowledge graph" width="100%"></a><br />
        <a href="docs/media/research-examples/04-History-Replay-Provenance.gif"><img src="docs/images/badges/mode-history.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>Trace a relationship to its source.</strong></a><br />
        Select a relationship in the knowledge graph to open the passages that support it.
      </td>
      <td width="33%" valign="top">
        <strong>History</strong><br />
        <a href="docs/media/research-examples/05-History-One-Shot-and-Replay.gif"><img src="docs/media/research-examples/05-History-One-Shot-and-Replay.gif" alt="A comparison of experimental conditions across papers alongside the cited table" width="100%"></a><br />
        <a href="docs/media/research-examples/05-History-One-Shot-and-Replay.gif"><img src="docs/images/badges/mode-history.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>Compare evidence across papers.</strong></a><br />
        Follow the citations to compare the studies’ assumptions, methods and results, and see which conclusions depend on the study conditions.
      </td>
      <td width="33%" valign="top">
        <strong>History</strong><br />
        <a href="docs/media/research-examples/06-History-Local-to-Shared-v3.gif"><img src="docs/media/research-examples/06-History-Local-to-Shared-v3.gif" alt="A foundation reclassified from Local to Shared, with the passages supporting the change" width="100%"></a><br />
        <a href="docs/media/research-examples/06-History-Local-to-Shared-v3.gif"><img src="docs/images/badges/mode-history.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>See how DocPin ranks and reassesses theoretical foundations.</strong></a><br />
        DocPin ranks formal prerequisites ahead of explanatory principles. Within each category, it gives priority to foundations with distinct uses supported by the sources (<code>Shared</code>). Reassessment can change a concept's classification and rank.
      </td>
    </tr>
  </tbody>
</table>

## Architecture

<a name="what-a-citation-supports-and-how-a-derivation-is-checked"></a>

### What citations support and how DocPin checks a derivation

<img src="docs/images/badges/mode-evidence.png" width="20" height="20" align="middle" alt="">&nbsp;<strong>Evidence</strong> records the premises each deduction requires. Suppose you use participant counts from a paper to calculate a new proportion. You can copy every count correctly and still get the wrong result by choosing the wrong denominator. If some premises cannot be established, DocPin records that limitation and separately evaluates what follows from the evidence available.

[![Evidence workflow and the conditions for citing an earlier premise in a later deduction](docs/images/evidence-method.png)](docs/images/evidence-method.svg)

*Figure 1. The upper panel follows a question from source investigation through drafting and independent review. The lower panel shows when a later deduction can cite the same passage for one of its premises.*

**Pi** manages model calls and sessions. **DocPin** sets the inputs and tool permissions for each role. Drafting and review use the same passages from the same source versions. The semantic review checks whether the answer reflects the sources and addresses the question. A separate mathematical and scientific review examines whether the stated conditions and intermediate steps justify the conclusion. DocPin uses SHA-256 hashes to link each review record to the exact answer text and inputs it covers. A revised answer undergoes a new review against the same sources.

A calculated result can cite the passage that supplies one of its inputs. Before reusing an earlier citation, DocPin checks that passage-level review found support for the same premise. Both the semantic and mathematical reviews must also link the later deduction to that premise. The software checks which source and answer text each review covers. The model assesses whether the reasoning holds.

- <img src="docs/images/badges/mode-quick.png" width="20" height="20" align="middle" alt="">&nbsp;<strong>Quick</strong> answers questions using the current document and recent conversation. It retrieves more page text when needed. Before changing an annotation, DocPin identifies the text span or annotation ID and checks the document and annotation versions. Quick answers bypass the independent review used in Evidence.

### Preserving an answer and reusing its evidence

DocPin saves the answer and its review record before sending them to the server. To resume interrupted work, it checks the request, source version and execution settings. If the server has not acknowledged delivery, DocPin resends the saved answer and checks the request ID, status and stored text in the server’s response. You can read an accepted answer while the knowledge graph is still updating.

[![Answer delivery and the separate path for adding reviewed knowledge to the graph](docs/images/evidence-execution-continuity.png)](docs/images/evidence-execution-continuity.svg)

*Figure 2. When the server saves an eligible answer, it also marks its citations for later processing by History. That work can be delayed or fail without affecting the saved answer.*

- <img src="docs/images/badges/mode-history.png" width="20" height="20" align="middle" alt="">&nbsp;<strong>History</strong> can extract concepts and relationships from a PDF before you ask a question about it. After that version has been analyzed, passages cited in reviewed Evidence answers can add to the graph.
  - **Candidate selection.** DocPin queries SQLite for active documents and nodes with references to the current source versions. The model compares concept names, aliases and summaries to narrow the set of papers and select node pairs to examine for equivalence or a relationship such as use or extension.
  - **Relationship assessment.** For each candidate pair, DocPin retrieves passages from both document versions. If independent review confirms that the nodes represent the same concept, DocPin merges them. If it confirms a specific relationship, DocPin records the relationship as a directed edge with the appropriate type. SQLite stores the document ID, analysis version and source item ID for each side.
  - **Retrieval for a new question.** Substring matches against concept names, aliases and summaries identify starting nodes. DocPin returns the starting nodes first, then ranks the other nodes it reaches within four hops using personalized PageRank. To support a claim in a new answer, it retrieves the relevant passages again, even for a concept listed under **Theoretical foundations**. Cross-paper comparisons undergo independent review against the sources on both sides.

  > <sub>Retrieval starts with matching terms and follows nearby graph connections. DocPin may miss a paper that uses different terminology if it cannot reach it through the graph within four hops.</sub>

[Research planning and premise dependencies](plugins/docpin/app/extensions/evidence-obligation-graph.js) · [Evidence execution](plugins/docpin/app/scripts/pi_evidence_answer.mjs) · [Answer and citation review](plugins/docpin/app/extensions/answer-quality.js) · [Quick document retrieval](plugins/docpin/app/extensions/quick-reader.js) · [History source retrieval](plugins/docpin/app/extensions/history-mode.js)

## Evaluation

The Evidence and History archive contains **1,031 requests** covering **477 distinct question texts**. For 243 answers, the archive contained the document versions needed to check every local citation. In **242 of those answers (99.6%)**, every local citation could be traced to the source item and its page.

For 36 distinct questions drawn from those 242 answers, the audit compared one cited passage with the statement it accompanied. Of the 36 passages, **13 (36.1%)** directly supported the statement and **20 (55.6%)** supplied inputs or premises used in the reasoning. Numerical results were independently recalculated for five questions in the same sample. The recalculations agreed with DocPin’s answers in **four of the five cases**. [Evaluation scope and individual findings](docs/evaluation/citation-audit.md)

The two examples below show how DocPin’s answers were assessed. In the first, a correct answer had to derive the loss gap for an incomplete cycle and explain what the resulting bound implies at C = 2. In the second, it had to distinguish the causal directions each source establishes from those it leaves open. The screenshots show the answers DocPin gave when the original Korean questions were run again.

<table>
  <thead>
    <tr>
      <th width="50%" align="left" valign="top">Evidence · Does the long-run average loss gap persist when the final cycle is incomplete?</th>
      <th width="50%" align="left" valign="top">History · Which causal directions can be identified in each example under the stated assumptions?</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td width="50%" align="left" valign="top"><a href="docs/evaluation/images/evidence-focus.png"><img src="docs/evaluation/images/evidence-focus.png" width="100%" alt="① The paper&#x27;s three-step lower bound, ② the answer&#x27;s calculation for one or two remaining steps, and ③ the boundary case C = 2"></a></td>
      <td width="50%" align="left" valign="top"><a href="docs/evaluation/images/history-focus.png"><img src="docs/evaluation/images/history-focus.png" width="100%" alt="① Neal&#x27;s cited passage, ② the structure identified in Runge&#x27;s example, and ③ the limit on identification in Neal&#x27;s figure"></a></td>
    </tr>
    <tr>
      <td width="50%" align="left" valign="top"><strong>① The published bound.</strong> The paper gives 2C − 4 as a lower bound on the gap between Adam’s cumulative loss and that of the best fixed decision over a three-step cycle. Here C is the loss coefficient at the first step.</td>
      <td width="50%" align="left" valign="top"><strong>① Shared premises.</strong> Both examples use the causal Markov and faithfulness assumptions to reason about causal structure from observed independences.</td>
    </tr>
    <tr>
      <td width="50%" align="left" valign="top"><strong>② The additional calculation.</strong> One extra step contributes exactly 2C to the loss gap. Two extra steps together contribute more than 2C − 2. Both results agree with an independent calculation.</td>
      <td width="50%" align="left" valign="top"><strong>② What Runge's example identifies.</strong> In the rerun, DocPin used the observed independences and the time ordering to rule out a direct edge between the outer variables and identify a collider at the middle variable, under the assumption of no hidden confounding. <a href="docs/evaluation/images/runge-focus.png">Box 2 and the answer</a></td>
    </tr>
    <tr>
      <td width="50%" align="left" valign="top"><strong>③ What the bound establishes.</strong> For C &gt; 2, the long-run average loss gap has a positive lower bound. At C = 2, the bound alone cannot tell us whether the average gap tends to zero.</td>
      <td width="50%" align="left" valign="top"><strong>③ What Neal's example leaves open.</strong> A chain and a common-cause structure imply the same conditional independence. The answer correctly explained why that information alone cannot distinguish them, consistent with Figure 11.2.</td>
    </tr>
    <tr>
      <td width="50%" align="left" valign="top"><a href="docs/evaluation/research-cases.md#evidence">Rerun with the proof excerpt (pp. 10–11) and a check of the calculation</a> · <a href="docs/evaluation/images/evidence.png">Full screenshot</a></td>
      <td width="50%" align="left" valign="top"><a href="docs/evaluation/research-cases.md#history">Source comparison and rerun</a> · <a href="docs/evaluation/images/history.png">Full screenshot</a></td>
    </tr>
  </tbody>
</table>

> <sub>Both examples were run with GPT‑6 Luna in DocPin 0.1.43. [Run conditions](docs/evaluation/research-cases.md#run-conditions) · [Assessment criteria](docs/evaluation/research-cases.md#assessment-criteria) · [GPT‑5.5 drafting and review times](docs/evaluation/writing-time.md)</sub>

## FAQ

<img src="docs/images/badges/faq-q.png" width="22" height="22" alt="Question"> **Can I use my existing OpenAI account? Do I need an API key?**<br />
<img src="docs/images/badges/faq-a.png" width="22" height="22" alt="Answer"> If your OpenAI account has access to a Codex model, you can use that account with Pi without a separate API key. Your account’s usage limits apply. Select a model in **Model settings** and run the connection check.

<img src="docs/images/badges/faq-q.png" width="22" height="22" alt="Question"> **I opened my first PDF and only Quick is available. When can I use Evidence and History?**<br />
<img src="docs/images/badges/faq-a.png" width="22" height="22" alt="Answer"> Evidence becomes available once the PDF's text, tables and figures have been processed. History becomes available once independently reviewed concepts and relationships have been added to the current project's knowledge graph.

<img src="docs/images/badges/faq-q.png" width="22" height="22" alt="Question"> **Can I keep the papers and knowledge graphs for different projects separate?**<br />
<img src="docs/images/badges/faq-a.png" width="22" height="22" alt="Answer"> Choose **Research Vault → New research** to save the current project and start a new one. Reopen a saved project to continue working with its papers and knowledge graph.

<img src="docs/images/badges/faq-q.png" width="22" height="22" alt="Question"> **If I sign in on another computer, will my research be there?**<br />
<img src="docs/images/badges/faq-a.png" width="22" height="22" alt="Answer"> Your research stays on the computer where you saved it. Export a `.docpin` file from **Research Vault**, then use **Import** in DocPin on the other computer. To use a model there, connect your account on that computer as well.

## Terms of use

The [**DocPin Source-Available License 1.1**](docs/license.md) permits personal use, research and internal business use, including private modifications. You may offer the unmodified official release as a free web service. Hosting a modified version for free or distributing separate copies outside your organization requires prior written permission. Selling copies or charging for access to a hosted version is prohibited. See the [license included in v0.1.50](https://github.com/jlee-ax/docpin/blob/v0.1.50/LICENSE) for the full terms.

Report bugs in [GitHub Issues](https://github.com/jlee-ax/docpin/issues) or propose code and documentation changes in a pull request from your fork. You retain copyright in your work. The PR form asks for your consent to include the contribution in official GitHub and plugin marketplace releases. The maintainer decides what goes into `main`.

### Third-party components

> **Bundled with the plugin**<br>
> [PDF.js](https://mozilla.github.io/pdf.js/) displays the original PDF in the browser, and [KaTeX](https://katex.org/) typesets equations in answers.
>
> **Downloaded during setup**<br>
> [Pi](https://pi.dev/) calls the selected model through your linked OpenAI account. [Docling Serve](https://github.com/docling-project/docling-serve) extracts text and tables from papers, and [SearXNG](https://docs.searxng.org/) searches for external sources.

Each component retains its own license. See the [third-party notices](THIRD_PARTY_NOTICES.md) for details.
