#!/usr/bin/env node
import { spawn, spawnSync } from "node:child_process";
import { createInterface } from "node:readline/promises";
import { stdin as input, stdout as output } from "node:process";
import { pathToFileURL, fileURLToPath } from "node:url";
import fs from "node:fs";
import path from "node:path";

const PROVIDER_ID = "openai-codex";

export function findPiPackageDir() {
  const pathParts = (process.env.PATH || "").split(path.delimiter);
  for (const part of pathParts) {
    const installed = path.resolve(part, "..", "@earendil-works", "pi-coding-agent");
    if (fs.existsSync(path.join(installed, "dist", "index.js"))) return installed;
    const candidate = path.join(part, "pi");
    if (fs.existsSync(candidate)) {
      const real = fs.realpathSync(candidate);
      let packageDir = path.dirname(real);
      for (let depth = 0; depth < 4; depth += 1) {
        if (fs.existsSync(path.join(packageDir, "dist", "index.js"))) return packageDir;
        packageDir = path.dirname(packageDir);
      }
    }
  }
  throw new Error("Could not locate Pi package. Run through npm exec with @earendil-works/pi-coding-agent.");
}

function openBrowser(url) {
  const commands = process.platform === "darwin"
    ? [["open", [url]]]
    : process.platform === "win32"
      ? [["cmd", ["/c", "start", "", url]]]
      : [["xdg-open", [url]]];
  for (const [command, args] of commands) {
    const result = spawnSync(command, args, { stdio: "ignore" });
    if (result.status === 0) {
      return true;
    }
  }
  return false;
}

function listProviders(authStorage) {
  return authStorage.getOAuthProviders().map((provider) => ({
    id: provider.id,
    name: provider.name,
    usesCallbackServer: provider.usesCallbackServer === true,
  }));
}

async function login() {
  const packageDir = findPiPackageDir();
  const pi = await import(pathToFileURL(path.join(packageDir, "dist", "index.js")));
  const modern = typeof pi.ModelRuntime?.create === "function";
  const authStorage = modern ? await pi.ModelRuntime.create({ allowModelNetwork: false }) : pi.AuthStorage.create();
  const provider = modern ? authStorage.getProvider(PROVIDER_ID) : authStorage.getOAuthProviders().find((item) => item.id === PROVIDER_ID);
  if (!provider) {
    throw new Error(`Pi OAuth provider not found: ${PROVIDER_ID}`);
  }

  const rl = createInterface({ input, output });
  const ask = async (question) => (await rl.question(question)).trim();
  try {
    console.log(`Starting Pi login for ${provider.name}.`);
    const interaction = {
      onAuth(info) {
        console.log("\nOpen this URL to continue Pi login:\n");
        console.log(info.url);
        if (info.instructions) {
          console.log(`\n${info.instructions}`);
        }
        if (!openBrowser(info.url)) {
          console.log("\nCould not open a browser automatically. Paste the URL into your browser.");
        }
      },
      onDeviceCode(info) {
        console.log(`\nOpen: ${info.verificationUri}`);
        console.log(`Code: ${info.userCode}`);
      },
      async onPrompt(prompt) {
        const suffix = prompt.placeholder ? ` (${prompt.placeholder})` : "";
        return ask(`${prompt.message}${suffix}: `);
      },
      onProgress(message) {
        console.log(message);
      },
      async onManualCodeInput() {
        return ask("\nComplete browser login, or paste the redirect URL/code here: ");
      },
      async onSelect(prompt) {
        console.log(`\n${prompt.message}`);
        prompt.options.forEach((option, index) => console.log(`  ${index + 1}. ${option.label}`));
        const choice = await ask(`Enter number (1-${prompt.options.length}) [1]: `);
        const index = choice ? Number.parseInt(choice, 10) - 1 : 0;
        return prompt.options[index]?.id;
      },
    };
    if (modern) {
      await authStorage.login(PROVIDER_ID, "oauth", {
        prompt: async (prompt) => {
          if (prompt.type === "select") return interaction.onSelect(prompt);
          if (prompt.type === "manual_code") return interaction.onManualCodeInput();
          return interaction.onPrompt(prompt);
        },
        notify: (event) => {
          if (event.type === "auth_url") interaction.onAuth(event);
          if (event.type === "device_code") interaction.onDeviceCode(event);
          if (event.type === "progress" || event.type === "info") interaction.onProgress(event.message);
        },
      });
    } else await authStorage.login(PROVIDER_ID, interaction);
    console.log("Pi login complete. Credentials were stored by Pi.");
  } finally {
    rl.close();
  }
}

async function main() {
  if (process.argv.includes("--list-providers")) {
    const packageDir = findPiPackageDir();
    const pi = await import(pathToFileURL(path.join(packageDir, "dist", "index.js")));
    const providers = typeof pi.ModelRuntime?.create === "function"
      ? (await pi.ModelRuntime.create({ allowModelNetwork: false })).getProviders().map((provider) => ({ id: provider.id, name: provider.name, usesCallbackServer: false }))
      : listProviders(pi.AuthStorage.create());
    console.log(JSON.stringify(providers, null, 2));
    return;
  }
  await login();
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) main().catch((error) => {
  console.error(error instanceof Error ? error.message : String(error));
  process.exit(1);
});
