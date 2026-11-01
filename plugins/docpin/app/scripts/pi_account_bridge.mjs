import path from "node:path";
import { pathToFileURL } from "node:url";
import { createRequire } from "node:module";
import fs from "node:fs";
import { findPiPackageDir } from "./pi_oauth_login.mjs";

const emit = (value) => process.stdout.write(JSON.stringify(value) + "\n");
const action = process.argv[2];
const abort = new AbortController();
const timer = setTimeout(() => abort.abort(), action === "login" ? 170000 : 30000);
try {
  const entry = path.join(findPiPackageDir(), "dist/index.js");
  const piVersion = JSON.parse(fs.readFileSync(path.join(path.dirname(entry), "../package.json"), "utf8")).version;
  const require = createRequire(entry);
  const pi = await import(pathToFileURL(entry));
  const aiDir = require.resolve.paths("@earendil-works/pi-ai").map((dir) => path.join(dir, "@earendil-works/pi-ai/dist")).find((dir) => fs.existsSync(path.join(dir, "compat.js")));
  if (!aiDir) throw new Error("pi_sdk_unavailable");
  const { completeSimple } = await import(pathToFileURL(path.join(aiDir, "compat.js")));
  const { getSupportedThinkingLevels } = await import(pathToFileURL(path.join(aiDir, "models.js")));
  const modern = typeof pi.ModelRuntime?.create === "function";
  const runtime = modern ? await pi.ModelRuntime.create({ allowModelNetwork: false }) : null;
  const auth = modern ? null : pi.AuthStorage.create();
  const registry = modern ? new pi.ModelRegistry(runtime) : pi.ModelRegistry.create(auth);
  const models = () => registry.getAvailable().filter((m) => m.provider === "openai-codex" && m.reasoning && m.input.includes("image"));
  const status = () => emit({ type: "status", pi_version: piVersion, auth: modern ? (runtime.getProviderAuthStatus("openai-codex").configured ? "connected" : "signed_out") : (auth.hasAuth("openai-codex") ? "connected" : "signed_out"),
    models: models().map((m) => ({ id: `${m.provider}/${m.id}`, name: m.name.slice(0, 120), efforts: getSupportedThinkingLevels(m).filter((e) => ["low", "medium", "high"].includes(e)) })).slice(0, 100) });
  if (action === "login") {
    if (modern) {
      await runtime.login("openai-codex", "oauth", {
        signal: abort.signal,
        prompt: async (prompt) => prompt.type === "select" ? "device_code" : Promise.reject(new Error("unsupported_login_prompt")),
        notify: (event) => {
          if (event.type === "device_code") emit({ type: "result", state: "waiting", login_url: event.verificationUri, user_code: event.userCode });
          if (event.type === "auth_url") throw new Error("unsupported_login_method");
        },
      });
      await runtime.refresh();
    } else {
      await auth.login("openai-codex", {
        signal: abort.signal,
        onSelect: async () => "device_code",
        onDeviceCode: ({ verificationUri, userCode }) => emit({ type: "result", state: "waiting", login_url: verificationUri, user_code: userCode }),
        onAuth: () => { throw new Error("unsupported_login_method"); },
        onPrompt: async () => { throw new Error("unsupported_login_prompt"); },
        onProgress: () => {},
      });
      registry.refresh();
    }
    status();
    emit({ type: "result", state: "complete", code: "signed_in" });
  } else if (action === "refresh") {
    status();
    emit({ type: "result", state: "complete", code: "refreshed" });
  } else if (action === "probe") {
    const model = models().find((m) => `${m.provider}/${m.id}` === process.argv[3]);
    if (!model) throw new Error("model_unavailable");
    const context = { messages: [{ role: "user", content: "Reply with OK only.", timestamp: Date.now() }] };
    const response = modern
      ? await runtime.completeSimple(model, context, { reasoning: "medium", maxTokens: 128, signal: abort.signal })
      : await (async () => {
        const { apiKey, headers } = await registry.getApiKeyAndHeaders(model);
        if (!apiKey) throw new Error("authentication_required");
        return completeSimple(model, context, { apiKey, headers, reasoning: "medium", maxTokens: 128, signal: abort.signal, maxRetries: 0 });
      })();
    if (response.stopReason === "error" || response.stopReason === "aborted" || !response.content?.some((c) => c.type === "text" && c.text.trim())) throw new Error(response.errorMessage || "provider_unavailable");
    emit({ type: "result", state: "complete", code: "connection_verified" });
  } else throw new Error("worker_failed");
} catch (error) {
  const message = String(error?.message || "");
  const code = action === "login" ? "login_failed"
    : /401|403|authentication|refresh token|unauthorized/i.test(message) ? "authentication_required"
    : /404|model.*(?:unavailable|not found|not supported|does not exist)|model_not_found/i.test(message) ? "model_unavailable" : "provider_unavailable";
  emit({ type: "result", state: "failed", code });
  process.exitCode = 1;
} finally { clearTimeout(timer); }
