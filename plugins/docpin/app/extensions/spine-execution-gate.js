import { setTimeout as delay } from "node:timers/promises";
import { requestJson } from "./docpin-client.js";

export function createSpineExecutionGate(claim, options = {}) {
  const request = options.request || requestJson;
  const pollMs = options.pollMs ?? 1000;
  const observe = options.observe || ((event) => {
    process.stdout.write(`${JSON.stringify({ type: "docpin_spine_scheduling", ...event })}\n`);
  });
  let pausedAt = null;
  let pausedMs = 0;
  let pauses = 0;
  const snapshot = () => ({ pauses, paused_ms: Math.round(pausedMs + (pausedAt === null ? 0 : performance.now() - pausedAt)) });
  return {
    snapshot,
    async wait(signal) {
      let failures = 0;
      for (;;) {
        signal?.throwIfAborted();
        const timeout = AbortSignal.timeout(5000);
        const requestSignal = signal ? AbortSignal.any([signal, timeout]) : timeout;
        let result;
        try {
          result = await request("/api/paper-agent/spine-heartbeat", {
            method: "POST",
            body: { source_id: claim.sourceId, artifact_generation: claim.artifactGeneration, claim_id: claim.claimId, cooperative: true },
            signal: requestSignal,
          });
        } catch {
          signal?.throwIfAborted();
        }
        if (result?.ok && result.data?.continue === true && typeof result.data.paused === "boolean") {
          failures = 0;
          if (!result.data.paused) {
            if (pausedAt !== null) {
              pausedMs += performance.now() - pausedAt;
              pausedAt = null;
              observe({ state: "resumed", ...snapshot() });
            }
            return;
          }
          if (pausedAt === null) {
            pausedAt = performance.now();
            pauses += 1;
            observe({ state: "paused", ...snapshot() });
          }
        } else {
          failures += 1;
          if (result?.data?.continue === false || [400, 401, 403, 404, 409].includes(result?.status) || failures >= 3) {
            throw new Error("semantic_spine_claim_unavailable");
          }
        }
        await delay(pollMs, undefined, { signal });
      }
    },
  };
}
