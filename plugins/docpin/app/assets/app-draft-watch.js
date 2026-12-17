// A SharedWorker and its named peers can all die with the first renderer.
// Each editing document also owns a dedicated standby. One Web Lock per
// browser profile and app instance keeps the entire group on one stream.
const instance = self.name.split(":")[0];
const tabs = new Set();
let session;

function announce(client) {
  for (const port of tabs) port.postMessage(client);
}

function release(port) {
  if (!tabs.delete(port)) return;
  port.close();
  if (!tabs.size) {
    session?.abort();
    session?.channel.close();
    session = null;
  }
}

async function maintain(current) {
  const client = crypto.randomUUID().replaceAll("-", "");
  let delay = 300;
  while (!current.signal.aborted) {
    const attempt = new AbortController();
    const cancel = () => attempt.abort();
    const timeout = setTimeout(cancel, 8000);
    current.signal.addEventListener("abort", cancel, { once: true });
    try {
      const response = await fetch("/api/app-updates", {
        method: "POST", cache: "no-store", credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-DocPin-Updates": "1" },
        body: JSON.stringify({ action: "watch-editors", instance, client }),
        signal: attempt.signal,
      });
      clearTimeout(timeout);
      if (current.signal.aborted) return;
      if (response.ok) {
        const reader = response.body.getReader();
        current.client = client;
        announce(client);
        current.channel.postMessage(client);
        delay = 300;
        while (!(await reader.read()).done) { /* Drain the loopback keepalive. */ }
      }
    } catch { /* Reconnect here, even if every document is suspended. */ }
    finally {
      clearTimeout(timeout);
      current.client = null;
      current.signal.removeEventListener("abort", cancel);
    }
    if (current.signal.aborted) return;
    await new Promise(resolve => setTimeout(resolve, delay));
    delay = Math.min(delay * 2, 8000);
  }
}

function start() {
  const current = session = new AbortController();
  const name = "docpin-stream-" + instance;
  current.channel = new BroadcastChannel(name);
  current.channel.onmessage = ({ data }) => {
    if (data === "join") {
      if (current.client) current.channel.postMessage(current.client);
    } else if (typeof data === "string" && /^[a-f0-9]{32}$/.test(data)) {
      announce(data);
    }
  };
  current.channel.postMessage("join");
  navigator.locks.request(name, { signal: current.signal }, () => maintain(current))
    .catch(() => {
      if (current.signal.aborted) return;
      announce(null);
      for (const port of tabs) release(port);
    });
}

function connect(port) {
  port.onmessage = ({ data: lock }) => {
    if (tabs.has(port) || typeof lock !== "string" || !/^[a-f0-9]{32}$/.test(lock)) return;
    if (!navigator.locks || !/^[a-f0-9]{32}$/.test(instance)) {
      port.postMessage(null);
      return;
    }
    tabs.add(port);
    // Release even if the tab closes without sending a final message.
    navigator.locks.request("docpin-edit-" + lock, { mode: "shared" }, () => release(port)).catch(() => {
      port.postMessage(null);
      release(port);
    });
    port.postMessage("ready");
    if (!session) start();
    else if (session.client) port.postMessage(session.client);
    else session.channel.postMessage("join");
  };
}

if ("onconnect" in self) self.onconnect = event => connect(event.ports[0]);
else connect(self);
