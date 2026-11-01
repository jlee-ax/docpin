import {unsafeMetadataString} from "../extensions/docpin-client.js";

// The existing live_research_progress.py wire is display-only, never evidence authority.
const PHASES = {
  planning: "Checking the request", structure: "Opening document structure", selecting: "Selecting relevant sections",
  reading: "Reading selected evidence", visual: "Inspecting selected page visuals", searching: "Finding external sources",
  candidates: "Comparing source candidates", fetching: "Opening the source", verifying: "Checking source support",
  closing: "Checking evidence coverage", drafting: "Composing the answer", reviewing: "Reviewing claims and citations",
  unavailable: "Continuing source recovery",
};
const STATES = new Set(["candidate", "selected", "reading", "checking", "unavailable", "query", "focus"]);
const STEPS = new Set(["inventory_inspected", "evidence_expanded", "evidence_selected", "visual_evidence_inspected",
  "visual_evidence_verified", "external_sources_verified", "evidence_closed", "composition_prepared", "answer_drafted",
  "answer_revised", "semantic_reviewed", "revision_reviewed"]);
const TOOLS = {
  docpin_inventory: ["inventory_inspected", "structure"], docpin_spine: ["inventory_inspected", "structure"],
  docpin_experience: ["inventory_inspected", "structure"], docpin_neighbors: ["inventory_inspected", "selecting"],
  docpin_evidence_candidates: ["inventory_inspected", "selecting"], docpin_structure_scout: ["evidence_expanded", "selecting"],
  docpin_execute_program: ["evidence_selected", "planning"], docpin_evidence: ["evidence_selected", "reading"],
  docpin_visual_evidence: ["visual_evidence_inspected", "visual"], docpin_visual_scout: ["visual_evidence_verified", "visual"],
  docpin_external_research: ["external_sources_verified", "searching"], docpin_close_evidence: ["evidence_closed", "closing"],
  docpin_composition_packet: ["composition_prepared", "drafting"], docpin_submit_draft: ["answer_drafted", "drafting"],
  docpin_review_draft: ["semantic_reviewed", "reviewing"],
};
const ID = /^(doc|pg|sec|txt|eq|fig|tbl|cap|ref|unk)-\d{4,8}-[0-9a-f]{8}$/;
const WEB_ID = /^web-[0-9a-f]{12}$/;
const PRIVATE = /https?:\/\/|file:\/\/|data:image|\/(?:Users|home|private|tmp|var|etc|Applications|Volumes)\/|[A-Za-z]:\\|\b(?:web-[0-9a-f]{12}|(?:doc|pg|sec|txt|eq|fig|tbl|cap|ref|unk)-\d{4,8}-[0-9a-f]{8})\b|<[^>]*>|[\x00-\x1f\x7f]/i;
const KINDS = {doc: "Document", pg: "Page", sec: "Section", txt: "Text", eq: "Equation", fig: "Figure",
  tbl: "Table", cap: "Caption", ref: "Reference", unk: "Document item"};
const record = value => value !== null && typeof value === "object" && !Array.isArray(value);
const exactKeys = (value, keys) => record(value) && Object.keys(value).length === keys.length
  && keys.every(key => Object.hasOwn(value, key));
const publicText = (value, limit) => typeof value === "string" && value.length <= limit
  && !/[^\x20-\x7e\p{P}]/u.test(value) && !PRIVATE.test(value) && !unsafeMetadataString(value);

export function researchProgressText(value, {bound = false} = {}) {
  if (!exactKeys(value, bound ? ["phase", "targets", "step", "summary"] : ["phase", "targets"])
    || typeof value.phase !== "string" || !Object.hasOwn(PHASES, value.phase)
    || !Array.isArray(value.targets) || value.targets.length > 3) return null;
  if (bound && (!STEPS.has(value.step) || !publicText(value.summary, 200)
    || value.summary && value.targets.length)) return null;
  if (value.targets.some(target => !exactKeys(target, ["label", "detail", "state"])
    || !STATES.has(target.state) || !publicText(target.label, 100) || !target.label.trim()
    || !publicText(target.detail, 60))) return null;
  const text = JSON.stringify(value);
  return text.length <= 800 ? text : null;
}

function excerpt(value) {
  if (typeof value !== "string" || value.length > 24 * 1024 || unsafeMetadataString(value)) return "";
  const text = value.replace(/\s+/g, " ").trim();
  if (!publicText(text, 24 * 1024)) return "";
  return text.length <= 100 ? text : `${text.slice(0, 97).trimEnd()}...`;
}

function workTargets(targets) {
  if (!Array.isArray(targets)) return [];
  const text = (value, limit) => publicText(value, 24 * 1024)
    ? value.length <= limit ? value.trim() : `${value.slice(0, limit - 3).trimEnd()}...` : "";
  return targets.slice(0, 3).filter(record).map(target => ({label: text(target.label, 100),
    detail: text(target.detail, 60), state: target.state})).filter(target => target.label && STATES.has(target.state));
}

const REVIEW_ROLES = {
  semantic_reviewer: "Claims, citations and explanation",
  math_fidelity_reviewer: "Equations, assumptions and derivations",
  math_counterexample_validator: "Proposed mathematical counterexample",
  citation_passage_reviewer: "Exact passages supporting the citations",
};
const WRITING_ROLES = {
  local_correction: "Answer correction against the frozen sources",
  fresh_author_repair: "Revising the designated answer sections",
};
const count = value => Number.isSafeInteger(value) && value >= 0 && value <= 100000 ? value : null;

// Host structure only: no answer text, prompts, findings or source excerpts are inspected.
export function answerWorkTargets({revision = false, targets = null, parts = null, derivations = null,
  paper = null, external = null} = {}) {
  const rows = [{label: revision ? "Revised answer" : "Initial answer", state: "focus",
    detail: count(targets) !== null ? `Writing ${targets} designated revision targets` : "Writing the requested explanation"}];
  if (count(parts) !== null) rows.push({label: "Requested scope", state: "focus",
    detail: `Requested parts: ${parts}${count(derivations) !== null ? `; planned derivations: ${derivations}` : ""}`});
  if (count(paper) !== null && count(external) !== null) rows.push({label: "Frozen source material", state: "focus",
    detail: `Paper items: ${paper}; external sources: ${external}`});
  return rows;
}

export function createEvidenceActivityTracker(onProgress, {sourceId = "", generation = ""} = {}) {
  const calls = new Map(), items = new Map();
  let reviewScope = null;
  let owner = null, liveText = "", phaseSequence = 0, draftCompletions = 0, reviewCompletions = 0;
  const emit = (kind, status, text = "") => {
    try {onProgress?.({kind, status, text});} catch { /* Display failure cannot interrupt research. */ }
  };
  const clearLive = () => {
    if (liveText) emit("research_live", "complete");
    liveText = "";
  };
  const boundResult = value => record(value) && sourceId && generation && value.source_id === sourceId
    && (value.generation || value.artifact_generation) === generation;
  const sourceMatches = value => !record(value) || (!value.source_id || value.source_id === sourceId)
    && (!value.generation || value.generation === generation)
    && (!value.artifact_generation || value.artifact_generation === generation);
  const projectItem = item => {
    const match = typeof item?.id === "string" ? item.id.match(ID) : null;
    if (!match || !sourceMatches(item)) return null;
    const kind = KINDS[match[1]];
    const label = [item.title, item.label, item.preview, item.excerpt, item.text, item.caption]
      .map(excerpt).find(Boolean) || kind;
    const page = [item.page, item.page_no, ...(Array.isArray(item.pages) ? item.pages.slice(0, 8) : [])]
      .find(value => Number.isInteger(value) && value > 0 && value <= 100000);
    return {label, detail: page ? `${kind}; Page ${page}` : kind, state: "reading"};
  };
  const remember = value => {
    if (!boundResult(value)) return;
    for (const records of [value.outline, value.items, value.records, value.selected_details,
      value.navigation?.items, value.inventory?.outline, value.neighborhood?.items]) {
      if (!Array.isArray(records)) continue;
      for (const item of records.slice(0, 60)) {
        const target = projectItem(item);
        if (!target) continue;
        items.delete(item.id); items.set(item.id, target);
        if (items.size > 256) items.delete(items.keys().next().value);
      }
    }
  };
  const publish = (call, phase, targets, summary = "") => {
    if (owner !== call || !calls.has(call.id)) return;
    const text = researchProgressText({phase, targets, step: call.step, summary}, {bound: true});
    if (text === null || text === liveText) return;
    call.display = {phase, targets, summary};
    liveText = text;
    emit("research_live", "active", text);
  };
  const begin = (id, step, phase, targets = [], summary = "") => {
    if (calls.has(id)) return null;
    if (calls.size >= 32) end(calls.values().next().value, "warning");
    clearLive();
    const call = {id, step}; calls.set(id, call); owner = call;
    // Only small metadata projections survive; native args, results and image blocks never do.
    emit(step, "active");
    publish(call, phase, targets, targets.length ? "" : summary || PHASES[phase]);
    return call;
  };
  const end = (call, status, text = "") => {
    if (!calls.delete(call.id)) return;
    if (owner === call) {
      clearLive(); owner = [...calls.values()].at(-1) || null;
      if (owner?.display) publish(owner, owner.display.phase, owner.display.targets, owner.display.summary);
    }
    if (![...calls.values()].some(active => active.step === call.step)) emit(call.step, status, text);
  };
  const update = (toolCallId, value) => {
    try {
      const call = calls.get(toolCallId);
      const text = researchProgressText(value);
      if (!call || owner !== call || text === null) return;
      const {phase, targets} = value;
      if (!targets.length && phase !== "planning") {call.display = null; clearLive(); return;}
      publish(call, phase, targets, targets.length ? "" : PHASES.planning);
    } catch { /* Ignore malformed optional metadata. */ }
  };
  // Host report callbacks have not passed through docpin-client.register's display bounds yet.
  const report = (toolCallId, phase, targets = []) => {
    try {update(toolCallId, {phase, targets: workTargets(targets)});} catch { /* Display-only projection. */ }
  };
  const reviewRow = (scope, role) => {
    if (!scope.rows.has(role)) scope.rows.set(role, {role, calls: new Set(), detail: "Review result received"});
    return scope.rows.get(role);
  };
  const observe = event => {
    if (typeof onProgress !== "function") return;
    try {
      const id = event?.toolCallId;
      if (typeof id !== "string" || !id || id.length > 200) return;
      if (event.type === "tool_execution_start") {
        if (!Object.hasOwn(TOOLS, event.toolName) || !sourceMatches(event.args)) return;
        let [step, phase] = TOOLS[event.toolName];
        if (event.toolName === "docpin_submit_draft" && draftCompletions) step = "answer_revised";
        if (event.toolName === "docpin_review_draft" && reviewCompletions) step = "revision_reviewed";
        const args = event.args || {};
        const ids = Array.isArray(args.ids) ? args.ids : Array.isArray(args.evidence_ids) ? args.evidence_ids
          : [args.evidence_id || args.section_id];
        const selected = [...new Set(ids.slice(0, 24).filter(value => typeof value === "string" && ID.test(value)))];
        const targets = selected.slice(0, 3).map(value => ({...(items.get(value)
          || {label: KINDS[value.match(ID)[1]], detail: "Selected document evidence"}),
          state: phase === "visual" ? "checking" : phase === "structure" ? "focus" : "reading"}));
        const call = begin(id, step, phase, targets);
        if (call) {call.tool = event.toolName; call.ids = selected;}
        return;
      }
      const call = calls.get(id);
      if (!call || event.toolName && event.toolName !== call.tool) return;
      if (event.type === "tool_execution_update") {
        const details = event.partialResult?.details;
        if (!sourceMatches(details)) return;
        const value = details?.research_live;
        if (value) update(id, value);
      } else if (event.type === "tool_execution_end") {
        const value = event.result?.details;
        let failed = event.isError === true || value?.ok === false || Boolean(value?.error) || !sourceMatches(value);
        // An accepted external transaction has its own web source id, not the document's id.
        if (call.tool === "docpin_external_research") failed = event.isError === true || value?.ok !== true
          || !WEB_ID.test(value?.source_id || "") || value?.external_research?.status !== "accepted"
          || value?.authority_review?.acceptable !== true || value.authority_review.source_id !== value.source_id;
        let detail = "";
        if (!failed) {
          if (["docpin_inventory", "docpin_neighbors", "docpin_evidence"].includes(call.tool)) remember(value);
          if (call.tool === "docpin_evidence" && boundResult(value)) {
            detail = (Array.isArray(value.records) ? value.records.slice(0, 60) : []).filter(item => sourceMatches(item)
              && call.ids.includes(item.id)).map(item => item.id).filter((id, index, ids) => ids.indexOf(id) === index)
              .slice(0, 4).join(", ");
          } else if (call.tool === "docpin_visual_evidence" && boundResult(value)) {
            detail = (Array.isArray(value.checked) ? value.checked.slice(0, 12) : []).filter(item => sourceMatches(item)
              && call.ids.includes(item.evidence_id)).map(item => item.evidence_id).slice(0, 1).join("");
          } else if (call.tool === "docpin_external_research") detail = value.source_id;
          if (call.tool === "docpin_submit_draft") draftCompletions++;
          if (call.tool === "docpin_review_draft") reviewCompletions++;
        }
        end(call, failed ? "warning" : "complete", detail);
      }
    } catch { /* Optional activity is isolated from native execution and authority receipts. */ }
  };
  const tracker = {
    observe, report,
    finishResearch() { emit("research_finished", "complete"); },
    reviewOutcome(review) {
      if (!record(review)) return;
      if (review.revision_required === true || review.evidence_supported === false || review.explanation_complete === false)
        emit("semantic_reviewed", "warning", "revision_needed");
      else if (review.requested_evidence_available === false)
        emit("semantic_reviewed", "warning", "limited_scope");
    },
    async run(step, phase, action, targets = [], summary = "") {
      if (typeof onProgress !== "function" || !STEPS.has(step) || !Object.hasOwn(PHASES, phase)) return action();
      const safeTargets = workTargets(targets);
      const safeSummary = typeof summary === "string" && summary.trim() && !/[^\x20-\x7e]/.test(summary)
        && researchProgressText({phase, targets: [], step, summary}, {bound: true}) !== null ? summary : "";
      const call = begin(Symbol(++phaseSequence), step, phase, safeTargets, safeSummary);
      try {const result = await action((phase, targets) => report(call.id, phase, targets)); end(call, "complete"); return result;}
      catch (error) {end(call, "warning"); throw error;}
    },
    async review(meta, action) {
      const scope = {active: true, meta, rows: new Map(), report: null};
      if (reviewScope) {
        reviewScope.active = false;
        if (reviewScope.call) reviewScope.call.display = null;
      }
      const title = meta.retry ? "Answer review: retry" : meta.retained ? "Retained explanation review"
        : meta.relink ? "Citation link review" : `Answer review: pass ${meta.generation}`;
      const overview = {label: title, state: "focus", detail:
        `Passages: ${meta.sections}; paper items: ${meta.paper}; web sources: ${meta.external}`};
      const publish = () => {
        if (!scope.active || reviewScope !== scope) return;
        const rows = [...scope.rows.values()].map(row => {
          const pending = [...row.calls];
          const current = pending.findLast(call => call.dispatches > 1)
            || pending.findLast(call => call.running) || pending.at(-1);
          return {...row, running: pending.length > 0, detail: current
            ? !current.running ? "Preparing model request" : current.dispatches > 1
              ? "Checking follow-up model call; awaiting result"
              : row.partition ? `Checking sections; ${row.partition}` : "Checking the answer; awaiting model result"
            : row.interrupted ? "Review interrupted; no completed result" : row.partition || row.detail};
        });
        // The current component stays visible; no history drawer or stale previous-pass results.
        rows.sort((a, b) => Number(b.running) - Number(a.running));
        scope.report?.("reviewing", [overview, ...rows.slice(0, 2).map(row => ({
          label: REVIEW_ROLES[row.role], state: row.running ? "checking" : "focus", detail: row.detail,
        }))]);
      };
      scope.publish = publish;
      const component = value => {
        try {
          if (!scope.active || reviewScope !== scope || value?.generation !== meta.generation
            || value.answer_sha256 !== meta.answerHash) return;
          if (value.role === "quality_math_partition_state") {
            const state = value.math_partition;
            if (!Array.isArray(state?.frame?.phases) || !Array.isArray(state.accepted)) return;
            const ids = new Set(state.frame.phases.map(part => part.part_id));
            const received = new Set(state.accepted.map(part => part?.phase?.part_id).filter(id => ids.has(id))).size;
            const row = reviewRow(scope, "math_fidelity_reviewer");
            row.partition = `${received}/${ids.size} section results received`;
          } else if (Object.hasOwn(REVIEW_ROLES, value.role)) {
            const row = reviewRow(scope, value.role);
            row.detail = value.rejected ? "Review feedback received; validation continues" : "Review result received";
          }
          publish();
        } catch { /* Optional status cannot affect checkpoint admission. */ }
      };
      try {
        return await tracker.run("semantic_reviewed", "reviewing", async report => {
          scope.report = report; scope.call = owner; reviewScope = scope;
          return action(component);
        }, [overview]);
      } finally {scope.active = false; if (reviewScope === scope) reviewScope = null;}
    },
    async child(spec, action, targets = []) {
      const reviewing = Object.hasOwn(REVIEW_ROLES, spec.role);
      const writing = Object.hasOwn(WRITING_ROLES, spec.role);
      if (!reviewing && !writing) return action(() => {});
      if (reviewing && reviewScope?.active && reviewScope.meta.generation !== spec.generation) return action(() => {});
      const scope = reviewing && reviewScope?.active && reviewScope.meta.generation === spec.generation ? reviewScope : null;
      const execute = async report => {
        const row = {role: spec.role, running: false, detail: "Preparing model request", dispatches: 0};
        const aggregate = scope ? reviewRow(scope, spec.role) : null;
        let settled = false;
        if (scope) {
          if (!aggregate.calls.size) aggregate.interrupted = false;
          aggregate.calls.add(row); scope.publish();
        }
        const dispatched = () => {
          try {
            if (settled) return;
            row.dispatches++; row.running = true;
            row.detail = row.dispatches > 1 ? "Checking follow-up model call; awaiting result"
              : aggregate?.partition ? `Checking sections; ${aggregate.partition}` : "Checking the answer; awaiting model result";
            if (scope) scope.publish();
            else report?.(reviewing ? "reviewing" : "drafting", targets.length ? targets : [{
              label: REVIEW_ROLES[spec.role] || WRITING_ROLES[spec.role], state: "focus",
              detail: reviewing ? row.detail : row.dispatches > 1
                ? "Writing follow-up model call; awaiting result" : "Writing the correction; awaiting model result",
            }]);
          } catch { /* No display operation may prevent provider dispatch. */ }
        };
        try {
          const result = await action(dispatched);
          settled = true;
          aggregate?.calls.delete(row);
          if (scope) scope.publish();
          return result;
        } catch (error) {
          settled = true;
          if (aggregate) {aggregate.calls.delete(row); aggregate.interrupted = true;}
          if (scope) scope.publish();
          throw error;
        }
      };
      return scope ? execute() : tracker.run(reviewing ? "semantic_reviewed" : "answer_revised",
        reviewing ? "reviewing" : "drafting", execute, targets.length ? targets : [{
          label: REVIEW_ROLES[spec.role] || WRITING_ROLES[spec.role], detail: "Preparing model request", state: "focus",
        }]);
    },
    clear() {
      if (reviewScope) reviewScope.active = false;
      clearLive(); owner = null;
      for (const step of new Set([...calls.values()].map(call => call.step))) emit(step, "warning");
      calls.clear(); items.clear();
    },
  };
  return tracker;
}
