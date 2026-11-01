import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

function packageCandidateFromExecutable(executable) {
  if (!fs.existsSync(executable)) return "";
  const candidate = path.resolve(path.dirname(fs.realpathSync(executable)), "..");
  return fs.existsSync(path.join(candidate, "dist", "index.js")) ? candidate : "";
}

export function findPiPackageDir() {
  const configured = process.env.DOCPIN_PI_PACKAGE_DIR;
  if (configured && fs.existsSync(path.join(configured, "dist", "index.js"))) {
    return path.resolve(configured);
  }
  if (process.argv[1]) {
    const candidate = packageCandidateFromExecutable(process.argv[1]);
    if (candidate) return candidate;
  }
  for (const entry of (process.env.PATH || "").split(path.delimiter)) {
    const installed = path.resolve(entry, "..", "@earendil-works", "pi-coding-agent");
    if (fs.existsSync(path.join(installed, "dist", "index.js"))) return installed;
    const candidate = packageCandidateFromExecutable(path.join(entry, "pi"));
    if (candidate) return candidate;
  }
  throw new Error("source_runtime_pi_package_missing");
}

export async function loadPiSdk() {
  const packageDir = findPiPackageDir();
  const pi = await import(pathToFileURL(path.join(packageDir, "dist", "index.js")));
  return { pi };
}

export function emptyResources(pi, systemPrompt) {
  return {
    getExtensions: () => ({ extensions: [], errors: [], runtime: pi.createExtensionRuntime() }),
    getSkills: () => ({ skills: [], diagnostics: [] }),
    getPrompts: () => ({ prompts: [], diagnostics: [] }),
    getThemes: () => ({ themes: [], diagnostics: [] }),
    getAgentsFiles: () => ({ agentsFiles: [] }),
    getSystemPrompt: () => systemPrompt,
    getAppendSystemPrompt: () => [],
    extendResources: () => {},
    reload: async () => {},
  };
}

export async function createPiIdentity(pi, modelName) {
  const modelRuntime = pi.ModelRuntime ? await pi.ModelRuntime.create({ allowModelNetwork: false }) : null;
  const authStorage = modelRuntime ? null : pi.AuthStorage.create();
  const modelRegistry = modelRuntime ? new pi.ModelRegistry(modelRuntime) : pi.ModelRegistry.create(authStorage);
  const separator = modelName.indexOf("/");
  const provider = separator > 0 ? modelName.slice(0, separator) : "openai-codex";
  const id = separator > 0 ? modelName.slice(separator + 1) : modelName;
  const model = modelRegistry.find(provider, id);
  if (!model) throw new Error(`source_runtime_model_missing:${modelName}`);
  return { authStorage, modelRuntime, modelRegistry, model };
}

export function sessionSettings(pi) {
  return pi.SettingsManager.inMemory({
    compaction: { enabled: false },
    retry: { enabled: true, maxRetries: 1 },
  });
}
