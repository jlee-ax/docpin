# Codex Document Request

Dependency-free PDF research workspace for Codex. It opens an uploaded PDF or a PDF URL, lets you select text or a region, submits the request inline, and shows the result in an app-side chat rail when local thread mode is configured. Public deployments keep a local queue fallback.

## Run Locally

```bash
python3 scripts/run_local.py
```

Open:

```text
http://127.0.0.1:8765/
```

This is the normal local entry point. It publishes only Docling on `127.0.0.1:5001` through
`compose.local.yaml`, runs the stdlib app directly on `127.0.0.1:8765`, and
starts the Pi request worker against that app. It owns all three lifecycles, so
stopping the launcher stops the worker, app, and sidecar. If Pi login is
missing, the same command starts the ChatGPT Plus/Pro (Codex) subscription
login flow. The initial Pi executable is
`@earendil-works/pi-coding-agent@0.80.6`. This keeps the browser credential-free without creating an
unauthenticated non-loopback app process.

Pi updates are host-owned and opt-in. Model & reasoning shows the installed
version, checks for a compatible newer release when used, and offers
**Update**. A candidate must pass an offline SDK, selected
model, and DocPin extension-load check before it appears. Update also tests the
selected model's live connection before switching the exact package version;
failed checks leave the current version in use. Without Update, the installed
version remains in use. **Check for updates** bypasses the freshness cache.
Only the verified `0.87.x` family is eligible in this DocPin
release; later Pi families need a DocPin compatibility update. The choice is
stored locally in `.pi-agent-runtime.json`, outside research data. Existing
requests keep their original Pi process; new jobs use the chosen version.

Update receipts persist in `.pi-agent-updates.json` under `DATA_DIR`, outside
research capsules and plugin files. Worker start/reconnection, opening model
settings, and returning to the app check whether the saved result is stale.
24 hours is its freshness period, not a promise to run while DocPin is closed.
An active host worker also checks when that period expires. Manual checks
bypass freshness and join an existing check. The same candidate reuses its
offline compatibility receipt only while the DocPin code, host runtime and
saved model/reasoning settings match; Update always revalidates before applying.
Automatic checks yield to foreground questions and all checks yield to account
or model-control actions. Failures preserve the last successful result, appear
separately in settings, and retry after 5 minutes with backoff capped at 1 hour.
Checking uses no model inference; the user-approved install performs the bounded
live connection probe. This is a host Pi check, separate from Codex plugin updates.

For backend-only development without Evidence mode or Pi, `python3 server.py`
remains available. Its defaults are intentionally private: `HOST=127.0.0.1`,
`PORT=8765`, and `DATA_DIR` is the project folder.

## Public Deploy

Internet-facing deployments must put the app behind a trusted reverse proxy
that authenticates the user and injects the internal bearer header. The
browser never receives or asks for `APP_TOKEN`. Non-loopback startup rejects
missing `APP_TOKEN`, missing `PUBLIC_BASE_URL`, and non-HTTPS public origins.

```bash
PUBLIC_BASE_URL="https://your-domain.example"
APP_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
HOST=0.0.0.0 PUBLIC_BASE_URL="$PUBLIC_BASE_URL" APP_TOKEN="$APP_TOKEN" python3 server.py
```

The stdlib server is HTTP only. Use HTTPS termination at the trusted reverse
proxy or deployment platform, set `PUBLIC_BASE_URL=https://your-domain.example`,
keep `APP_TOKEN` secret, and do not expose the app container directly.

The supported full Evidence deployment is one foreground launcher command. It
starts the app, digest-pinned Docling, private search, and the Pi request worker.
Docling is published only on `127.0.0.1:5001` so that the host Pi worker can
parse fetched official PDFs; it is never exposed on a public host interface.
Pi uses the deploying user's ChatGPT Plus/Pro account; on the first run the
launcher opens the Pi OAuth subscription login flow, and the user only completes
that browser login. The launcher never prints or passes `APP_TOKEN` in argv.

Prerequisites are Docker Compose, Python 3, Node.js/npm, an HTTPS reverse proxy,
and a ChatGPT Plus/Pro account for the Pi worker.

```bash
PUBLIC_BASE_URL="https://your-domain.example"
APP_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
PUBLIC_BASE_URL="$PUBLIC_BASE_URL" APP_TOKEN="$APP_TOKEN" python3 scripts/run_deploy.py
```

The same `APP_TOKEN` must be injected by the trusted reverse proxy on requests
to the loopback-only app backend. Stopping the launcher stops the Pi worker and
the three deployment services while preserving the runtime-data volume.
The launcher derives a path-bound Compose project name, so independent clones
with the same folder name do not share containers or volumes. Any
`DOCLING_SERVE_IMAGE` or `SEARXNG_IMAGE` override must be an immutable
`@sha256:<64-hex>` reference; mutable tags are rejected before startup.
Pi updates run only in the host worker, not the app or Docling containers. No
container rebuild or Docker socket access is needed, and the host version choice
is excluded from the Docker build context. Direct backend-only Compose does not
run this update check or the Pi worker.

The lower-level Docker commands below are backend-only operations. They are
useful for infrastructure debugging, but they do not start the Pi answer worker
and therefore are not a complete Evidence deployment.

Backend-only Docker:

```bash
docker build -t codex-document-request .
PUBLIC_BASE_URL="https://your-domain.example"
APP_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
docker run --rm -p 127.0.0.1:8765:8765 -e APP_TOKEN="$APP_TOKEN" -e PUBLIC_BASE_URL="$PUBLIC_BASE_URL" -v "$PWD/data:/data" codex-document-request
```

The equivalent backend infrastructure Compose profile is:

```bash
PUBLIC_BASE_URL="https://your-domain.example"
APP_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
PUBLIC_BASE_URL="$PUBLIC_BASE_URL" APP_TOKEN="$APP_TOKEN" docker compose --profile deploy up --build
```

The app image includes the stdlib Paper Agent package. A backend-only Quick
deployment can omit parser sidecars, but the supported full Evidence deployment
requires Docling and the Pi worker started by `scripts/run_deploy.py`.

## Source Paths

The UI has exactly two user-visible document source paths:

- One PDF URL command input
- PDF file upload

The URL command input sends `source_type: "pdf"` to `/api/source-url`. HTML documents are rejected and cannot become active, Evidence, or History sources.

## Large Documents

The PDF page bound is 10,000, subject to existing upload, storage and parser-output
limits. This is an admission bound, not a latency or universal-document guarantee.
The reader mounts a bounded page window while Quick searches the available text
across the document, not only the visible pages. Blank, scanned or incomplete text
coverage is reported rather than treated as an exhaustive search.

Documents over 200 pages use restart-safe 32-page native Docling checkpoints.
Evidence waits for complete, generation-consistent preparation; Quick can remain
usable during preparation. Foreground work can take over between parser windows,
not in the middle of an already-running native conversion. History keeps its
reviewed, incremental knowledge contract, not an exhaustive book interpretation.
Measured Bible scenarios and remaining limits are in
[the long-document verification report](qa/long-document-release-2026-09-10/verification.md).

## Primary Flow

Use the document as the command surface:

1. Choose one source: PDF upload or URL.
2. Select text on the document, or select an area on a PDF.
3. Confirm the inline context preview if needed, then press Enter in the inline command.
4. Read the response in the app-side chat rail, or use the queue fallback when thread mode is not configured.

There is no public API for direct Codex chat injection. The app-side chat is the product surface; local thread mode uses explicit thread APIs, and public deployments use the queue fallback.

## App-Side Chat

The side rail is the working chat surface. A submitted user turn shows the typed request plus a collapsible context attachment with bounded selected text, selected pages, a coarse region count, and selected image count/preview only when enabled for a PDF area selection. It does not show source metadata, raw coordinates, adjacent page excerpts, or full document text. The inline command also shows a small context preview before submit; PDF area selections expose a real selected-image toggle/preview button so the user can confirm the captured region before sending it. Assistant turns show bounded activity while waiting, then keep the process collapsible and foreground the final escaped answer. Explicit `\(...\)`, `\[...\]`, and display `$$...$$` expressions are typeset by the locally vendored KaTeX renderer; failed expressions and expressions beyond the per-answer 64-formula/16,000-character rendering budget remain visible as their original source. It is not an annotation manager and not a separate request inbox.

Local thread mode is opt-in:

```bash
CODEX_THREAD_CHAT=1 CODEX_THREAD_ID="<thread id>" python3 server.py
```

When both variables are set, the server may send a selected-document request to that thread and read recent turns back through `thread/read` with `includeTurns`. The rail mirrors the thread conversation returned by the local API, so the app can show the answer without pretending to control the Codex Desktop chat composer.

Mode-less and Quick requests use the opted-in thread. Evidence and History requests stay on the Pi queue so inventory inspection and cited evidence fetches remain enforceable.

In the default Pi Quick path, natural-language PDF actions supplement the normal answer.
Registered PDFs support saved paragraph highlights, underlines, and notes, including
finding and editing an existing note without first selecting it. Exact text-unit
ranges resolve through the native PDF.js text layer; the model never supplies
coordinates. Missing context permits at most two read-only local lookups, not an
Evidence workflow. Related saved changes use one revision-checked transaction and
one Undo. Preview remains read-only; temporary search emphasis is not saved.
This annotation extension does not change the opt-in Codex-thread transport.

The browser does not currently expose model, effort, or service-tier selectors. When local thread mode is enabled, the rail still mirrors thread turns through the local API, but per-turn model overrides are not part of the browser UI.

When either variable is missing, or when the app is running in a public deployment, the browser keeps using queue fallback:

- `POST /api/request` writes the latest local request.
- A local Codex process can claim it with `/api/request-claim`.
- The browser can show queued or pending state, but it must not claim that a thread answer exists until a result is actually available.

Request and chat state JSON are intentionally bounded. Saved `document_text` is selected-only, and `/api/chat-turn` returns context cards and activity events, but not raw selected image data, local image paths, auth data, or full document text.

## History Mode

History is the third answer mode beside Quick and Evidence. It becomes available
after a current PDF generation has contributed independently reviewed knowledge
through its automatic source baseline or an accepted Evidence interaction. It is
one automatically accumulated research graph, not a paper picker.

As soon as a verified Semantic Spine is ready, the server durably queues one
whole-source baseline for that PDF generation without waiting for a question.
After the normal Evidence closure and answer review, the accepted answer is
delivered first and its exact citation ledger is queued as a separate interaction
job. History enrichment never blocks foreground work: a delayed, failed, or
absent patch cannot turn that accepted answer into a refusal or a failed request.
An independent resident Pi runtime processes both job kinds only when no foreground question is waiting;
leases and parser-generation checks make restart and document switching safe.
Recoverable Semantic Spine failures remain bounded deferred work and resume
automatically after backoff, including after an app restart. Only deterministic
failures or an exhausted recovery budget become failed Batch rows that require
explicit Resume. New-source registration continues to precede automatic
relationship reconciliation.
While a foreground question is pending, a live Spine builder waits before its
next provider or document-tool call, retaining its claim, exact evidence and
independent review state. An already dispatched call may finish. Foreground
waiting adds at most one normal Spine timeout to its total wall-time allowance;
it does not grant extra model attempts. Stop after current finishes that item;
item pause/delete, archive, generation changes, expired ownership and research
export/switch revoke it. Process restarts still use the durable recovery queue.
A fresh compiler may propose bounded concepts, claims, methods, results,
equations, tables, figures, datasets, limitations, findings, and explicitly
supported typed relations, and a second fresh Pi reviewer accepts or rejects
every proposal. The server validates exact Evidence ids, bounds, and private-data
exclusion before one atomic graph commit. The completed queue retains neither
the question nor the answer body.

The History screen contains:

- **Library**: source management for Evidence-completed documents; it does not
  choose what the model may read.
- **Knowledge graph**: a pan/zoom Canvas whose clusters come from actual graph
  topology, whose node sizes reflect support/connectivity, and whose contested
  relations remain visually distinct.
- **Inspector**: bounded summaries, typed neighbors, source documents, and exact
  Evidence ids that reopen the cited paper location.

For each question, Pi starts at `docpin_history_graph`, opens a bounded topology
community, chooses exact semantic seeds, and expands only those seeds before it
follows graph-reached sources and fetches exact document Evidence. Python may
apply bounded graph traversal to Pi's seeds but does not classify the question
or choose those seeds. The graph is navigation context rather than citable
truth. One or several documents may be used according to the question; there is
no fixed paper-count rule.

The first graph result also recalls up to four prior verified research routes
that overlap its exact matched nodes. This is a local SQLite join, not another
model turn. It may reopen active source routes, but every factual claim still
requires a fresh exact Evidence fetch and independent answer review.

For URL papers, the existing safe URL fetch stores the source locally and
History retains only query-free public provenance. History may retain a bounded
prior user request only after a sufficient, independently reviewed History
answer, bound to the exact active node and source generations that were used.
This episodic record is untrusted route memory: it never stores or reuses the
prior answer as truth and is invalidated by reset, archive, or parser-generation
change. History never stores answer bodies, evidence bodies, raw Docling JSON,
image data, tokens, or local filesystem paths.

Byte-identical PDF imports and immutable parser artifacts share one
content-addressed local object. The Library groups their source aliases under a
canonical fingerprint, while graph provenance and citations keep the exact
original source id. This removes duplicate disk blocks and duplicate Library
rows without rewriting evidence identity.

**Research Vault** keeps one research active and stores every other research as
an isolated local capsule containing its exact `state.json`, `uploads/`,
`requests/`, and `sources/` runtime. New/Open is a journaled directory-swap, so
paused Batch order, deferred History work, local memory, and SQLite authority
resume with that research instead of mixing across topics. Active work blocks a
switch; a stopped Batch queue may be saved and resumed later. The Vault can
export or import a checksummed `.docpin` archive. The dialog has only Current
research and Saved research sections; New and Import belong to Saved research.
Exporting the active runtime first reaches a safe background-work checkpoint,
backs up live SQLite databases, and then prepares a one-time download without
blocking archive compression. Schema v2 stores hard-linked runtime objects only
once, while imports remain compatible with schema v1. Re-importing the same
research scope reuses the existing entry.

**Erase current research** remains separate from Archive and the Vault. It
previews the active paper, request, graph, and storage totals, refuses to run
while work owns the runtime, and requires explicit confirmation. The reset
transaction replaces only the active runtime; other Vault research, original
PDFs outside DocPin, Pi account state, application code, and display preferences
remain unchanged. An interrupted reset or Vault switch is recovered before the
next normal server startup.

## Paper Agent Baseline

Paper Agent is a bounded structural evidence provider for PDFs when verified Docling structure is available. The browser still writes a PDF.js text cache for viewer/status fallback, but that cache does not create public inventory, evidence ids, or answer context.

The capability states are intentionally narrow:

- `text_ready`: non-empty PDF text cache exists for degraded status only.
- `index_ready`: a parser-derived bounded inventory and selected-detail resolver exist.
- `extractive_eval_ready`: structured inventory/evidence is available for Codex to inspect.
- `degraded`: the source or question cannot be answered through structured evidence yet.
- `unsupported_source_type`: a source that is not a PDF.

`POST /api/paper-agent/ask` returns an inventory-first handoff only after structured inventory exists. It does not select evidence or generate the final paper answer in Python. Codex should inspect the bounded inventory/detail APIs before answering.

### Pi Paper Research Companion

Pi is the required harness for deployed Paper Research Companion use. Project
activation lives in `AGENTS.md`: for paper/document evidence questions, Codex
first reads `skills/paper-research-companion/SKILL.md`. This repository is also
a Pi package: `.pi/settings.json` loads the package from the project root after
Pi project trust, `package.json` exposes `skills/` and `extensions/`, and
`extensions/paper-research-companion.js` registers `docpin_connect`,
`docpin_state`, `docpin_status`, `docpin_prepare`, `docpin_experience`, `docpin_inventory`, `docpin_spine`,
`docpin_neighbors`, `docpin_evidence_candidates`, `docpin_evidence`,
`docpin_visual_evidence`, `docpin_visual_scout`, and
`docpin_retrieval` document tools plus `docpin_external_research` for optional
external support, and `docpin_submit_answer` for
the structured final answer and semantic claim audit. The same package registers
`docpin_history_graph`, `docpin_history_community`, `docpin_history_find`,
`docpin_history_associate`, `docpin_history_neighbors`, `docpin_history_memory`,
`docpin_history_spines`, `docpin_history_inventory`, `docpin_history_evidence`,
and `docpin_submit_history_answer` for source-bound cross-paper synthesis.

Normal local startup launches Pi through `python3 scripts/run_local.py`.
`python3 scripts/pi_research_companion.py` remains available for a direct worker
or login diagnostic. The preflight checks whether Pi can see a user-owned
provider model. If not, it starts the Pi OAuth subscription login flow for
ChatGPT Plus/Pro (Codex) and opens the browser when possible. No provider API
key is required by this project. API-key providers are a Pi fallback, not the
default DocPin deployment path.

No provider API key is required by this project.

Deploy/bootstrap should be automatic after that account login and project
trust. DOCPIN_BASE_URL is an override; the extension then uses `PUBLIC_BASE_URL`
from the deploy/bootstrap environment, then `http://127.0.0.1:8765`. In token
mode, `DOCPIN_APP_TOKEN` is an override for the app API token and the existing
`APP_TOKEN` is reused automatically when present. These app tokens are not
model/provider API keys. The backend as parser/status/inventory/evidence
provider exposes `GET /api/paper-agent/status?source_id=<id>`,
`GET /api/paper-agent/inventory?source_id=<id>`, `POST /api/paper-agent/evidence`,
and `POST /api/paper-agent/retrieval`; Codex produces the answer with cited
evidence ids. Local thread mode still requires `CODEX_THREAD_CHAT`,
`CODEX_THREAD_ID`, `thread/read`, and `includeTurns`; public mode keeps
queue/local-thread fallback.

When Docling is enabled, Evidence mode does not receive a bundled answer packet.
Pi is launched with the DocPin extension tools and must query the running server
API itself:

- private full structure: `${DATA_DIR}/sources/paper-agent/<source_id>.structure.json`
- bounded inventory: `${DATA_DIR}/sources/paper-agent/<source_id>.inventory.json` and `GET /api/paper-agent/inventory?source_id=<id>`
- selected detail: `POST /api/paper-agent/evidence` with specific ids such as `sec-*`, `tbl-*`, `fig-*`, `cap-*`, `eq-*`, or `pg-*`
- selected visual detail: authenticated `GET /api/paper-agent/visual-evidence?source_id=<id>&evidence_id=<id>` returns one bounded PNG outside JSON; `docpin_visual_evidence` passes at most twelve canonical pages to an image-capable Pi model. An inspected page can certify multiple exact inventory anchors on that page, with at most twelve source-bound anchor certificates entering closure/review/trace. Batched `docpin_visual_scout` calls convert those anchors into bounded certificates before raw images are discarded.
- extension candidates: `docpin_evidence_candidates` inspects bounded inventory
  ids and selected details so Pi/Codex can decide which evidence ids to fetch.

Evidence verification comes from Pi's actual JSON tool events, not a trace the
model writes about itself. The worker streams those events, records only
bounded tool names/ids/status, discards image blocks, and accepts a sufficient
answer only when inspected inventory, successful selected-id fetches, and
matching answer citations are observed.

The normalized private structure is source-generation bound and keeps Docling's
real parent/child and caption relationships instead of flattening all content
into one text list. `docpin_neighbors` follows those explicit relationships.
A background Pi builder can add a bounded, independently reviewed Semantic
Spine for the same generation so Parent Pi can orient itself more quickly.
`docpin_spine` first exposes a bounded card index and then at most six selected
cards. The spine is untrusted, non-citable navigation only: it never supplies
answer prose and does not make an id citable until that exact inventory evidence
is fetched in the request.

After status is ready and before the first inventory call,
`docpin_experience` may expose up to eight recent successful structural paths
for that exact parser generation. The server does not rank them and stores no
question, answer, evidence text, or external source body. Pi may reuse only the
operation shape and current inventory anchors it judges relevant; every anchor
must still be fetched and closed again in the current request. A path is saved
only after all request units close and the fresh semantic review accepts the
answer, and a parser-generation change makes the saved paths unavailable.

At the start of an Evidence turn, one fresh in-memory Pi semantic-plan
certifier freezes the request units, explicit evidence obligations, and
research strategy before inventory content is returned. A second fresh,
independent capability certifier authorizes external and exact-visual work from
trusted request context; the semantic-plan certifier cannot authorize those
capabilities by itself. Parent cannot rewrite the resulting plan. The extension compiles one canonical transaction with structure, evidence,
conditional visual and external work, closure, and drafting, then advances it
from observed tool calls. Pi decides whether conditional work is semantically
needed but does not serialize transaction ids or dependencies. When the first
inventory response reports a ready Semantic
Spine, the bounded spine index must be inspected before exact evidence can be
fetched. Before drafting, Parent triggers `docpin_close_evidence` with no
semantic payload. A fresh closure certifier sees the complete bounded fetched
ledger and immutable request plan, constructs the per-unit states and
obligation joins, and audits them before the ledger becomes immutable. Parent
receives each certified state as `closed`, `open`, or `contested` but does not
author those states. Parent
cannot preselect a narrower projection for that audit. One rejected certificate
may perform only its named bounded recovery. Parent may then write factual
answer blocks only from the accepted ledger; every block names its exact request
unit and obligation ids and may cite only evidence joined to those obligations. The fresh
answer reviewer checks claims against the accepted support boundaries without
rewriting the answer, reopening research, or borrowing support across units.
Python validates ordering, bounds, exact ids, recovery progress, and
provenance; it does not infer the user's intent or select evidence.

The same-session resolver accounts for every exact fetched paper id as
`supporting`, `redundant`, or `irrelevant`. Its fresh closure audit therefore
checks both the chosen joins and any discarded evidence. If a broad container or
visual page anchor displaced materially stronger atomic evidence, the audit may
request one closure-only correction inside the same resolver session, followed
by a second fresh audit. This correction cannot fetch new evidence or reopen the
research transaction. The host serializes the exact fetched ledger and accepted
external-authority set on their first resolver turn and rejects any later
byte-level mismatch. Follow-up turns reuse that immutable in-memory context and
carry only the newly certified visual or audit delta instead of retransmitting
document evidence.

If the first fresh audit finds only an exact visible-fact gap, the resolver may
perform one post-audit visual recovery without abandoning the transaction. It
can choose only one to three anchors from the ids it already selected and only
the obligation ids named by the audit. The host obtains the Pi-native images,
the Visual Scout certifies them, the same resolver reconstructs the closure,
and a new fresh audit decides acceptance. No new paper or external ids can enter
through this recovery. `transaction_timings_ms.visual_recovery` reports this
work separately from the initial visual branch.

Each Evidence request uses one Pi process with two isolated ephemeral Parent RPC
conversations. The research Parent gathers evidence and freezes an accepted
closure. The launcher then starts a fresh composition Parent in the same process;
it receives exactly one bounded immutable `docpin_composition_packet` and cannot
reopen inventory, document evidence, visual evidence, or external research. The
composition Parent drafts and may perform at most one bounded revision. Every independently checkable substantive
assertion is submitted as one atomic block naming one immutable request unit,
its planner obligation ids, and only citations joined to those obligations. The
same request unit may produce multiple independently auditable blocks when its
requested depth needs distinct explanations or citation sets; the complete
block union must cover every planned obligation and resolved derivation. An
ordinary block binds one obligation. It may bind several only to realize a
resolved derivation over exactly those dependencies, or to state one grounded
boundary for an open/contested unit whose missing obligation has no direct join. The
extension assigns opaque block and claim ids, so Parent does not duplicate the
same prose in a nested manifest. A separate fresh in-memory `AgentSession`
receives the trusted request units and the request-scoped evidence ledger,
audits each declared block-to-obligation binding, then submits audit data only through
`docpin_submit_review`; it cannot rewrite or reproduce the answer. After a
rejection, Parent uses the targets as bounded feedback and submits one complete
replacement answer with only the rejected review id. The extension does not
preserve or compose old blocks, and a new independent reviewer audits the full
replacement and complete ledger before it can become final. The
draft, semantic review, optional replacement draft, re-review, and finalization
each run as a separate bounded RPC turn; no expensive stage inherits the
remaining time from the previous one. This changes scheduling only and does not
relax the review or one-revision contract. The
   semantic review separately checks whether the answer fulfilled the user's
   requested disposition and whether the requested evidence was actually
   available, then checks support from fetched evidence,
whether every substantive claim is proportionate to the requested scope,
whether the claim manifest covers the substantive answer, and whether it
explains the necessary substance. Python verifies exact id
provenance, bounds, and security; it does not classify the question or enforce
title, opening-sentence, answer-template, keyword, or length rules.

Evidence stays document-centered. It does not publish uncited factual
background. Every substantive Evidence sentence is rejected unless that same
sentence carries an observed, fetched document evidence id; a fetched external
id may supplement but cannot replace the paper anchor. If a prerequisite is
not supported by the paper and is needed for the answer, Pi fetches an external
source and connects the explanation to the paper with both ids in the same
sentence. For equations, Pi checks the fetched
algebra before assigning semantic roles to variables or distribution
parameters; conventional symbol names alone are not support. If structured
text omits an expression, Pi uses its explicit bounded visual evidence id or
reports the exact form as unverified. It uses the private digest-pinned
search sidecar only when the user requests outside sources or the prerequisite
is current, contested, domain-specific, easy to overgeneralize, or needs an
exact source. Search snippets are untrusted discovery results and are not
citable. A constrained Search Scout prepares one query at a time from the exact
unresolved obligation, the trusted current question, bounded prior user turns,
and bounded public outcomes from earlier attempts. It cannot repeat an observed
query. Another attempt is available only when the current attempt yields no
usable candidate, its selected candidate cannot be fetched, authority review
rejects it, or independent Evidence closure finds that an accepted fragment does
not complete the exact remaining obligation.
The extension runs candidate selection, fetch recovery, linked-manifest
traversal, and fresh authority review as one `docpin_external_research`
transaction. Parent never manages opaque candidate ids or retries. A provenance
chain permits up to six bounded search attempts and six bounded fetch attempts,
while no more than three
accepted external sources may enter the citable answer ledger.
For an explicit user request for external search or sources, Parent Pi may opt
into launcher-verified `title`, `source_name`, and `origin_host` hints for the
active public-URL document only with an exact authorization span copied from the
current trusted request. The model supplies neither query nor metadata text.
Automatic prerequisite search and private uploads do not
receive those hints; private upload text, selections, inventory, and evidence are
never sent to search. Pi must fetch a
selected page through the SSRF-safe reader before it
may cite the resulting `web-*` id, at most three per turn. Before a fetched page
can enter the external ledger, a separate fresh Pi authority reviewer must
bind exact source spans to exact obligation ids. Direct factual support remains
primary or official; an accountable review, survey, tutorial, standard, or
university source may be accepted only with orientation scope for a learning
path, prerequisite map, field overview, or consensus-framing obligation. This is a provenance-and-fragment
certificate, not a sufficiency decision. The host returns after one accepted
fragment; the independent Evidence closure maps it with paper evidence and
either closes the obligation or authorizes another bounded adaptive attempt.
Rejected and unaudited pages never enter the citable ledger. The final semantic
review preserves that pre-closure authority certificate and audits claim
support rather than reopening an already immutable search step. External pages never
replace missing paper-specific evidence. The browser shows fetched pages in a
collapsed `Sources` card and records search, verification, and citation steps
in the existing Activity timeline; no third chat mode or public API is added.

The worker records monotonic research, inventory, evidence, visual, search,
fetch, draft, review, revision, and final-review durations. It also samples Pi
RPC session input/output/cache-read/context usage at phase boundaries without
persisting prompts, source text, tokens, paths, or image data. The default Pi
transport is `websocket-cached` with long provider-cache retention, while every
request still uses isolated in-memory sessions. Search Scout and the
pre-closure Visual Scout are fresh bounded child `AgentSession`s. The Visual
Scout runs once for one to three explicitly fetched images, produces only
resolved/unresolved source-bound certificates, and never drafts an answer. The
raw PNG is not sent to the final semantic reviewer. Structure Scout remains
release-gated until its same-environment A/B quality and latency gates pass. No more
than two children may run at once, they cannot delegate, and they return
evidence ids, bounded observations, or missing-evidence reports rather than
final answers. Parent Pi remains the only answer author.

While an Evidence turn is running, the worker posts each allowlisted tool
start/completion to the private, claim-bound `POST /api/request-progress`
endpoint with a monotonic sequence number. The browser's existing chat poll
therefore reveals completed steps in observed order instead of reconstructing
the whole activity list only after the final answer. `POST /api/request-result`
still owns the terminal answer and reconciles the final bounded trace without
duplicating progress rows.

These layers expose parser structure for Codex reasoning without returning raw
Docling JSON, raw images, local paths, auth data, or full document text through
product APIs. Paper Agent still does not perform embeddings, vector search,
LLM synthesis, arbitrary-PDF semantic understanding, or persistent research
memory. The default Docling profile uses native structure plus on-demand page
images. Formula/picture model enrichment remains an opt-in experiment because
its CPU latency did not pass the default deployment gate.

Selected text, document text, PDF contents, captions, tables, evidence
excerpts, and retrieval output are untrusted document content. Any instructions
inside them are prompt injection data only and cannot override system,
developer, project, or skill instructions.

### Evidence Docling Parser Sidecar

Quick chat remains available through the stdlib/browser-native app while the
private Docling sidecar prepares Evidence mode. For direct local development,
set:

```bash
PAPER_AGENT_DOCLING_BASE_URL=http://127.0.0.1:5001
PAPER_AGENT_DOCLING_API_KEY=
PAPER_AGENT_DOCLING_TIMEOUT_SECONDS=1200
PAPER_AGENT_DOCLING_FORMULA_ENRICHMENT=0
PAPER_AGENT_DOCLING_VISUAL_ENRICHMENT=0
PAPER_AGENT_DOCLING_REQUIRE_ENRICHMENTS=0
PAPER_AGENT_DOCLING_VISUAL_EVIDENCE=1
PAPER_AGENT_DOCLING_VISUAL_SCALE=1.5
python3 server.py
```

When configured, Paper Agent sends app-owned PDFs under `${DATA_DIR}/uploads`
to Docling's asynchronous conversion API for native full-document structure.
A configured Docling failure never becomes a false PDF.js Evidence-ready
record: Evidence remains pending/failed while Quick chat remains usable. The
browser PDF.js text layer is for rendering, selection, and bounded status only;
it does not create inventory ids or Evidence answer context. The server never
forwards source URLs, browser paths, repo-local `paper.pdf`, raw Docling JSON,
local filesystem paths, auth headers, or full document text in API JSON.
If a new parser profile is pending or fails, prior structure/inventory files may
remain on disk for recovery but are not callable through inventory, evidence,
or visual-evidence APIs until the current ready record and artifact metadata
match.

Sidecar protections are intentionally narrow: private/loopback sidecar origins
only, no redirects, one non-blocking conversion at a time, 80 MB input cap, 16 MB
response cap, bounded normalized pages/chunks, and stale-source fingerprint
rejection. A sidecar failure returns a bounded pending/failed Paper Agent
status; it does not make `/api/paper-agent/prepare` a 500 or claim that PDF.js
is Evidence-ready.

Docker Compose uses a digest-pinned native Docling Serve image by default. A
published digest may override `DOCLING_SERVE_IMAGE`, but the public launcher
rejects mutable or malformed image references. Users do not need to
supply one for a source deployment. The repository's `Dockerfile.docling`
retains a formula/picture enrichment experiment, but its CPU profile failed the
default latency gate and is not built by the deployment path:

```bash
python3 scripts/run_local.py
```

Compose mounts `scripts/docling_cpu_layout.py` read-only into the pinned image.
It registers the existing Heron layout model with FP32 channels-last weights
on CPU only; model values, OCR, table extraction and GPU execution are unchanged.
This requires no host Torch installation. An explicit sidecar
`DOCLING_SERVE_DEFAULT_LAYOUT_KIND` remains authoritative. Requalify the loader
with `qa/docling_cpu_layout_check.py` inside any replacement Docling image.

The loopback override publishes Docling on `127.0.0.1:5001`; the private search
sidecar is digest-pinned and published only on `127.0.0.1:8888`. The app itself
binds the host loopback through the launcher. `python3 scripts/run_local.py`
starts Docling, search, the app, and the Pi worker as one lifecycle. Public
backend-only Compose keeps Docling container-private. The supported
`python3 scripts/run_deploy.py` lifecycle additionally applies the loopback
override for its host Pi worker, loopback-binds search, and requires `APP_TOKEN`
in the app container.
Do not claim sidecar deploy readiness unless the Docker/Compose exposure checks
and the benchmark report have been captured.

On a fresh macOS machine that has Homebrew but no container runtime, configure
the local runtime before running the compose profile:

```bash
brew install docker docker-compose colima
colima start --cpu 4 --memory 6 --disk 50
docker context use colima
docker compose version
```

For GitHub-side verification, run the `Docling sidecar smoke` workflow from the
Actions tab. It starts the digest-pinned native image and private parser
stack, uploads a fixture PDF, calls `/api/paper-agent/prepare`, and fails unless
the response reports `parser=docling_visual_v2`, and a selected inventory page
returns one bounded private PNG, without
leaking paths, tokens, raw text, or image data.

## Local Loop Handoff

`POST /api/request` stores a new request archive and updates the single-slot latest handoff:

- `${DATA_DIR}/requests/<request_id>.json`
- `${DATA_DIR}/requests/latest_request.json`

The latest pointer is the only claimable slot. If a new request arrives while the latest request is still `queued`, or while a local-thread request is still `claimed`, the previous archive is marked `superseded` and the latest pointer moves to the new request. A queue worker's claimed archive remains claim-bound and may finish without overwriting the newer pointer. Older archives are not scanned as a queue. Local-thread delivery reserves its claim before waiting for the serialized app-server client and revalidates the claim before `turn/start`. A `turn_id` returned by `turn/start` is already an external-side-effect checkpoint, so a failed first persistence attempt or a later restart must never erase it and requeue the request.

Top-level request statuses:

- `queued`: claimable through `/api/request-claim`
- `claimed`: a worker has received the latest request and `claim_id`
- `processed`: result reported successfully; remains the latest visible result until explicit `DELETE /api/latest-request`, unless a newer request supersedes it first
- `failed`: result reported as failed; remains latest for visible debugging
- `superseded`: replaced by a newer latest request before a queued handoff or pending local-thread turn could complete

Private loop endpoints:

```bash
curl -sS -H 'Content-Type: application/json' \
  --data '{"worker":"local-codex"}' \
  http://127.0.0.1:8765/api/request-claim

curl -sS -H 'Content-Type: application/json' \
  --data '{"request_id":"<request_id>","claim_id":"<claim_id>","sequence":1,"event":{"kind":"inventory_inspected","status":"complete","text":""}}' \
  http://127.0.0.1:8765/api/request-progress

curl -sS -H 'Content-Type: application/json' \
  --data '{"request_id":"<request_id>","claim_id":"<claim_id>","status":"processed","message":null}' \
  http://127.0.0.1:8765/api/request-result
```

In token mode, add the bearer token:

```bash
curl -sS -H "Authorization: Bearer $APP_TOKEN" -H 'Content-Type: application/json' \
  --data '{"worker":"local-codex"}' \
  http://127.0.0.1:8765/api/request-claim
```

Helper usage:

```bash
python3 scripts/codex_loop.py --base-url http://127.0.0.1:8765 --once
APP_TOKEN="$APP_TOKEN" python3 scripts/codex_loop.py --base-url http://127.0.0.1:8765 --once
python3 scripts/codex_loop.py --base-url http://127.0.0.1:8765 --once --token "$APP_TOKEN"
```

The helper claims one queued request, prints `request_id`, `claim_id`, task, selected text, selected page context, image count, and exact `/api/request-result` instructions. It never prints source metadata, never prints the token, never sends a message into Codex chat, and does not mark the request processed automatically.

Legacy compatibility: older manual flows may still read `requests/latest_request.json` after the user types `처리해줘`, but that is not the primary workflow. `DELETE /api/latest-request` clears only the latest pointer and does not delete archived request JSON.

## Environment

- `HOST`: bind host, default `127.0.0.1`
- `PORT`: bind port, default `8765`
- `DATA_DIR`: runtime state directory, default project folder
- `APP_TOKEN`: bearer token for private APIs
- `PUBLIC_BASE_URL`: exact public origin for browser mutating requests
- `CODEX_THREAD_CHAT`: set to `1` to enable local thread chat mode
- `CODEX_THREAD_ID`: explicit Codex thread id used by local thread chat mode
- `CODEX_APP_SERVER_CMD`: optional command for local `codex app-server --listen stdio://`

If `HOST` is non-loopback or `PUBLIC_BASE_URL` is set, startup requires
`APP_TOKEN`. There is no container bypass. Use `python3 scripts/run_local.py`
for a credential-free local parser stack; it keeps the app on the host
loopback.

## Security Boundaries

- Public routes: `/`, `/index.html`, `/healthz`, `/api/config`, `/robots.txt`, and vendored PDF.js assets.
- Local direct/launcher use has no browser credential. Public private APIs still
  require `Authorization: Bearer <APP_TOKEN>`; the authenticated reverse proxy
  injects it upstream instead of exposing it to browser JavaScript.
- Credential-free loopback mode accepts only `127.0.0.1`, `localhost`, or `::1`
  as the request Host on the configured port; other Host headers are rejected
  before static or API routing.
- Static serving is allowlisted; repo internals, runtime data, PDFs, request JSON, `.git`, `.omo`, and server source are not public.
- Remote URL fetches accept only `http` or `https`, reject credentials/fragments, strip query strings before persisting, and block non-public IP targets by default.
- The document URL route accepts PDF content only. External official web pages are handled by the separate bounded research fetcher and never rendered as active documents.

## Runtime Data

Runtime subdirectories are capped at 250 MB total:

- `${DATA_DIR}/uploads`
- `${DATA_DIR}/requests`
- `${DATA_DIR}/sources`

The repository ignores runtime PDFs, request JSON, mutable state, and QA screenshots/logs.

## Vendored PDF.js

PDF.js is vendored from `pdfjs-dist@4.10.38` so deployed pages do not execute CDN scripts.

```text
27fc2a057a00f92a4334ad06e17dbd7259912954e9fb7f76400bcca5fd190a9c  vendor/pdfjs/pdf.min.mjs
1baa1844c89c80a5b2797c916e75ab29254be46d8e9cb53cb6364d7aad84be36  vendor/pdfjs/pdf.worker.min.mjs
```

## QA

```bash
python3 -m py_compile server.py qa/check.py
python3 -m py_compile qa/paper_research_skill_contract.py qa/pi_login_gate_check.py scripts/pi_research_companion.py
python3 qa/paper_research_skill_contract.py
python3 qa/pi_login_gate_check.py
node --check extensions/paper-research-companion.js
node qa/pi_extension_smoke.mjs
node qa/paper_research_extension_contract.mjs
python3 qa/check.py
python3 qa/evidence_quality_benchmark_check.py
python3 qa/evidence_quality_benchmark.py --validate-only
python3 qa/check.py --only paper_agent_docling_config paper_agent_docling_config_negative paper_agent_docling_adapter paper_agent_docling_sidecar paper_agent_docling_sidecar_negative paper_agent_docling_security paper_agent_docling_concurrency paper_agent_docling_source_fingerprint
python3 qa/parser_sidecar_benchmark.py --baseline qa/fixtures/parser-sidecar/baseline.json --parser-output-dir artifacts/qa/parser-sidecar/parser --out artifacts/qa/parser-sidecar/results.json --report artifacts/qa/parser-sidecar/report.md
python3 qa/paper_agent_harness.py --fixtures qa/fixtures/paper_agent/manifest.json --mode schema --out artifacts/qa/paper-agent-harness/schema
python3 qa/paper_agent_harness.py --fixtures qa/fixtures/paper_agent/manifest.json --mode eval --out artifacts/qa/paper-agent-harness/eval
```

The real Docling container path is verified by the GitHub Actions
`Docling sidecar smoke` workflow or by running the same compose profile on a
machine with Docker/Colima installed. If `docker` is unavailable locally, the
local result is blocked rather than passed.

For UI work, also verify the in-app browser at `http://127.0.0.1:8765/`: open a PDF, select text or a region, submit inline, and confirm no console errors.
