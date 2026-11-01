import fs from "node:fs";
import path from "node:path";
import {fileURLToPath, pathToFileURL} from "node:url";
import {findPiPackageDir} from "../extensions/source-anchored/pi-sdk-loader.js";

// Installation exercises registration only, with no credentials or model requests.
globalThis.fetch = () => { throw new Error("setup_probe_network_forbidden"); };
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const packageDir = findPiPackageDir();
const sdk = await import(pathToFileURL(path.join(packageDir, "dist/index.js")));
if (typeof sdk.createAgentSession !== "function" || typeof sdk.createExtensionRuntime !== "function") {
  throw new Error("setup_pi_sdk_incompatible");
}
const {loadExtensions} = await import(pathToFileURL(path.join(packageDir, "dist/core/extensions/loader.js")));
const settings = JSON.parse(fs.readFileSync(path.join(root, "package.json"), "utf8"));
const entries = settings.pi.extensions.map(entry => path.resolve(root, entry));
const loaded = await loadExtensions(entries, root);
if (loaded.errors.length || loaded.extensions.length !== entries.length) throw new Error("setup_extension_load_failed");
console.log(JSON.stringify({ok: true, extensions: entries.length, model_calls: 0}));
