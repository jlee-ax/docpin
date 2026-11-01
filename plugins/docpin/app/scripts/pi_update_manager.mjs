#!/usr/bin/env node
import { spawnSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { findPiPackageDir } from "./pi_oauth_login.mjs";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const statePath = process.env.DOCPIN_PI_RUNTIME_FILE
  ? path.resolve(process.env.DOCPIN_PI_RUNTIME_FILE) : path.join(root, ".pi-agent-runtime.json");
const packageName = "@earendil-works/pi-coding-agent";
const emit = (value) => process.stdout.write(`${JSON.stringify(value)}\n`);
const compatible = (version) => /^0\.87\.\d{1,4}$/.test(version) && Number(version.split(".")[2]) >= 1;
const newer = (a, b) => {
  const left = a.split(".").map(Number), right = b.split(".").map(Number);
  for (let index = 0; index < 3; index += 1) if (left[index] !== right[index]) return left[index] > right[index];
  return false;
};

function command(args, timeout = 60000, input) {
  const npmCli = path.join(path.dirname(process.execPath), "node_modules", "npm", "bin", "npm-cli.js");
  if (process.platform === "win32" && !fs.existsSync(npmCli)) throw new Error("pi_update_npm_missing");
  const executable = process.platform === "win32" ? process.execPath : "npm";
  const invocation = process.platform === "win32" ? [npmCli, ...args] : args;
  const result = spawnSync(executable, invocation, { cwd: root, encoding: "utf8", timeout, input, maxBuffer: 1024 * 1024, windowsHide: true });
  if (result.error || result.status !== 0) throw new Error("pi_update_command_failed");
  return result.stdout.trim();
}

export async function probeQuickNative(packageDir) {
  const saved = Object.fromEntries(["DOCPIN_QUICK_RESULT_CONTEXT", "DOCPIN_QUICK_DOCUMENT"].map(key => [key, process.env[key]]));
  const originalFetch = globalThis.fetch;
  let network = false;
  const context = {transport: "docpin-quick-result-v1", run_id: randomBytes(16).toString("hex"),
    document: {source_id: "quick-probe-source", research_scope_id: "quick-probe-scope", fingerprint: "a".repeat(64), revision: 0}};
  try {
    process.env.DOCPIN_QUICK_RESULT_CONTEXT = JSON.stringify(context);
    process.env.DOCPIN_QUICK_DOCUMENT = JSON.stringify(context.document);
    globalThis.fetch = () => { network = true; throw new Error("pi_update_quick_network_forbidden"); };
    const load = relative => import(pathToFileURL(path.join(packageDir, relative)));
    const pi = await load("dist/index.js");
    const {loadExtensions} = await load("dist/core/extensions/loader.js");
    const {AuthStorage} = await load("dist/core/auth-storage.js");
    const {createFauxCore, fauxAssistantMessage: message, fauxToolCall: call} = await load("node_modules/@earendil-works/pi-ai/dist/providers/faux.js");
    const credentials = AuthStorage.inMemory();
    const registry = pi.ModelRuntime ? new pi.ModelRegistry(await pi.ModelRuntime.create({
      credentials, modelsPath: null, refreshOnCreate: false, allowModelNetwork: false,
    })) : pi.ModelRegistry.inMemory(credentials);
    const submit = "docpin_quick_submit", sibling = "docpin_quick_probe_read";
    const provider = `docpin-quick-probe-${randomBytes(8).toString("hex")}`;
    for (const scenario of ["valid", "mixed_before", "mixed_after", "duplicate", "invalid_schema", "invalid_answer"]) {
      const loaded = await loadExtensions([path.join(root, "extensions/quick-result.js")], root);
      if (loaded.errors.length || loaded.extensions.length !== 1
          || !loaded.extensions[0].tools.has(submit) || !loaded.extensions[0].tools.has("docpin_quick_read")) {
        throw new Error("pi_update_quick_registration_failed");
      }
      const params = {answer: "Offline Quick compatibility answer.", viewer_intent: {requested: false, actions: []}};
      if (scenario === "invalid_schema") delete params.answer;
      if (scenario === "invalid_answer") params.answer = " ";
      const finalCall = call(submit, params, {id: "submit"});
      const readCall = call(sibling, {}, {id: "read"});
      const calls = scenario === "mixed_before" ? [readCall, finalCall]
        : scenario === "mixed_after" ? [finalCall, readCall]
        : scenario === "duplicate" ? [finalCall, call(submit, params, {id: "duplicate"})] : [finalCall];
      const faux = createFauxCore({provider, api: provider});
      faux.appendResponses([message(calls, {stopReason: "toolUse"})]);
      let providerCalls = 0, abortedCalls = 0, session, unsubscribe, timer;
      registry.registerProvider(provider, {api: provider, apiKey: "offline-only", baseUrl: "https://example.invalid",
        models: [faux.getModel()], streamSimple: (...args) => {
          if (args[2]?.signal?.aborted) {
            abortedCalls++;
            const aborted = createFauxCore({provider, api: provider});
            aborted.appendResponses([message("", {stopReason: "aborted"})]);
            return aborted.streamSimple(...args);
          }
          if (++providerCalls !== 1) throw new Error("pi_update_quick_followup_forbidden");
          return faux.streamSimple(...args);
        }});
      try {
        const loader = {
          getExtensions: () => loaded, getSkills: () => ({skills: [], diagnostics: []}),
          getPrompts: () => ({prompts: [], diagnostics: []}), getThemes: () => ({themes: [], diagnostics: []}),
          getAgentsFiles: () => ({agentsFiles: []}), getSystemPrompt: () => "Offline Quick compatibility check.",
          getAppendSystemPrompt: () => [], extendResources: () => {}, reload: async () => {},
        };
        ({session} = await pi.createAgentSession({cwd: root,
          model: registry.find(provider, faux.getModel().id),
          ...(pi.ModelRuntime ? {modelRuntime: registry.runtime} : {modelRegistry: registry}),
          noTools: "all", tools: [submit, sibling], resourceLoader: loader,
          sessionManager: pi.SessionManager.inMemory(root),
          settingsManager: pi.SettingsManager.inMemory({compaction: {enabled: false}, retry: {enabled: false}}),
          customTools: [{name: sibling, label: sibling, description: "Offline nonterminating read fixture.",
            parameters: {type: "object", properties: {}}, execute: async () => ({content: [], details: {read: true}})}],
        }));
        await session.bindExtensions({mode: "json", onError: () => { throw new Error("pi_update_quick_extension_failed"); }});
        const ends = [];
        let settled = false;
        unsubscribe = session.subscribe(event => {
          if (event.type === "tool_execution_end" && event.toolName === submit) ends.push(event);
          if (event.type === "agent_end") settled = true;
        });
        await Promise.race([
          session.prompt("Submit the offline Quick result.").then(() => session.waitForIdle()),
          new Promise((_, reject) => { timer = setTimeout(() => {
            void session.abort(); reject(new Error("pi_update_quick_timeout"));
          }, 5000); }),
        ]);
        if (!settled || providerCalls !== 1 || abortedCalls > 1 || network
            || ends.length !== (scenario === "duplicate" ? 2 : 1)) throw new Error("pi_update_quick_lifecycle_failed");
        if (scenario === "valid") {
          const end = ends[0], details = end.result?.details;
          if (end.isError !== false || end.result?.terminate !== true || abortedCalls
              || details?.received !== true || details.intent_observed !== true
              || details.tool_call_id !== "submit" || details.run_id !== context.run_id
              || details.transport !== context.transport || JSON.stringify(details.document) !== JSON.stringify(context.document)
              || details.answer !== params.answer || JSON.stringify(details.viewer_intent) !== JSON.stringify(params.viewer_intent)) {
            throw new Error("pi_update_quick_receipt_failed");
          }
        } else if (ends.some(end => end.result?.details?.received === true)) {
          throw new Error("pi_update_quick_invalid_batch_accepted");
        }
      } finally {
        clearTimeout(timer); unsubscribe?.(); session?.dispose(); registry.unregisterProvider(provider);
      }
    }
  } catch {
    throw new Error("pi_update_quick_incompatible");
  } finally {
    globalThis.fetch = originalFetch;
    for (const [key, value] of Object.entries(saved)) {
      if (value === undefined) delete process.env[key]; else process.env[key] = value;
    }
  }
}

async function probe(version, modelName) {
  const packageDir = findPiPackageDir();
  const installed = JSON.parse(fs.readFileSync(path.join(packageDir, "package.json"), "utf8"));
  if (installed.version !== version) throw new Error("pi_update_version_mismatch");
  const pi = await import(pathToFileURL(path.join(packageDir, "dist", "index.js")));
  if (typeof pi.ModelRuntime?.create !== "function" || typeof pi.createAgentSession !== "function" || typeof pi.defineTool !== "function") throw new Error("pi_update_sdk_incompatible");
  const runtime = await pi.ModelRuntime.create({ allowModelNetwork: false, refreshOnCreate: false });
  const [provider, id] = modelName.split("/");
  const model = runtime.getModel(provider, id);
  if (!model || !model.reasoning || !model.input.includes("image")) throw new Error("pi_update_model_missing");
  const loader = {
    getExtensions: () => ({ extensions: [], errors: [], runtime: pi.createExtensionRuntime() }),
    getSkills: () => ({ skills: [], diagnostics: [] }),
    getPrompts: () => ({ prompts: [], diagnostics: [] }),
    getThemes: () => ({ themes: [], diagnostics: [] }),
    getAgentsFiles: () => ({ agentsFiles: [] }),
    getSystemPrompt: () => "Compatibility check.",
    getAppendSystemPrompt: () => [], extendResources: () => {}, reload: async () => {},
  };
  const { session } = await pi.createAgentSession({
    cwd: root, modelRuntime: runtime, model, thinkingLevel: "medium", noTools: "all",
    resourceLoader: loader, sessionManager: pi.SessionManager.inMemory(root), settingsManager: pi.SettingsManager.inMemory(),
  });
  try {
    if (session.sessionFile !== undefined || session.getActiveToolNames().length) throw new Error("pi_update_session_incompatible");
  } finally { session.dispose(); }
  await probeQuickNative(packageDir);
}

function stage(version, modelName) {
  command(["exec", "--ignore-scripts", "--yes", "--package", `${packageName}@${version}`, "--", "node", fileURLToPath(import.meta.url), "probe", version, modelName], 90000);
  const output = command(["exec", "--ignore-scripts", "--yes", "--package", `${packageName}@${version}`, "--", "pi", "--approve", "--offline", "--no-session", "--model", modelName, "--thinking", "medium", "--no-builtin-tools", "--mode", "rpc"], 15000, '{"type":"get_commands","id":"compat"}\n');
  const reply = output.split("\n").map((line) => { try { return JSON.parse(line); } catch { return null; } }).find((line) => line?.id === "compat");
  const commands = reply?.success && reply?.data?.commands;
  if (!Array.isArray(commands) || !["docpin-context", "docpin-composition", "docpin-enrichment"].every((name) => commands.some((item) => item?.name === name && item?.source === "extension"))) throw new Error("pi_update_extension_incompatible");
}

function save(version) {
  const temporary = `${statePath}.${randomBytes(8).toString("hex")}.tmp`;
  try {
    fs.writeFileSync(temporary, `${JSON.stringify({ version })}\n`, { flag: "wx", mode: 0o600 });
    fs.renameSync(temporary, statePath);
  } finally { if (fs.existsSync(temporary)) fs.unlinkSync(temporary); }
}

if (process.argv[1] && fs.existsSync(process.argv[1])
    && fs.realpathSync(process.argv[1]) === fs.realpathSync(fileURLToPath(import.meta.url))) try {
  const [action, modelName, requestedVersion] = process.argv.slice(2);
  if (action === "probe") {
    await probe(modelName, requestedVersion);
  } else if (action === "check" || action === "install") {
    if (!/^openai-codex\/[a-zA-Z0-9._-]{1,100}$/.test(modelName || "")) throw new Error("pi_update_model_invalid");
    const current = fs.existsSync(statePath) ? JSON.parse(fs.readFileSync(statePath, "utf8")).version : "0.87.1";
    if (!/^\d{1,4}\.\d{1,4}\.\d{1,4}$/.test(current)) throw new Error("pi_update_state_invalid");
    const versions = JSON.parse(command(["view", packageName, "versions", "--json", "--silent"], 20000));
    if (!Array.isArray(versions)) throw new Error("pi_update_catalog_invalid");
    const candidate = versions.filter((version) => compatible(version) && newer(version, current)).sort((a, b) => newer(a, b) ? 1 : -1).at(-1) || "";
    if (action === "install" && (requestedVersion !== candidate || !candidate)) throw new Error("pi_update_candidate_changed");
    if (candidate && (action === "install" || candidate !== requestedVersion)) stage(candidate, modelName);
    if (action === "check") emit({ type: "update", version: candidate });
    else {
      const result = command(["exec", "--ignore-scripts", "--yes", "--package", `${packageName}@${candidate}`, "--", "node", path.join(root, "scripts/pi_account_bridge.mjs"), "probe", modelName], 45000);
      if (!result.split("\n").some((line) => { try { return JSON.parse(line).code === "connection_verified"; } catch { return false; } })) throw new Error("pi_update_connection_failed");
      save(candidate);
    }
    emit({ type: "result", state: "complete", code: action === "check" ? "update_checked" : "updated" });
  } else throw new Error("pi_update_action_invalid");
} catch {
  emit({ type: "result", state: "failed", code: "update_failed" });
  process.exitCode = 1;
}
