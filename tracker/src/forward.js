/** Talking to the app, and keeping an older host awake. */
import { dueOpens, endBackoff, markDelivered, markFailed } from "./store.js";

// The app accepts up to 100. A run sends at most BATCHES * BATCH_SIZE, which
// stays well inside the 50 subrequests and 50 queries a free invocation gets.
export const BATCH_SIZE = 50;
export const BATCHES = 5;
// waitUntil ends 30 s after the response, which must include the D1 update.
const IMMEDIATE_TIMEOUT_MS = 20 * 1000;
// A cron run can wait for a cold app.
const CRON_TIMEOUT_MS = 90 * 1000;
const PING_TIMEOUT_MS = 90 * 1000;

const withoutSlash = (url) => url.replace(/\/+$/, "");
const configured = (env) => Boolean(env.APP_URL && env.TRACKING_FORWARD_TOKEN);

/** The event ids the app says it has dealt with. Throws if it did not say. */
async function post(env, opens, timeout) {
  const response = await fetch(`${withoutSlash(env.APP_URL)}/internal/opens`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Tracking-Token": env.TRACKING_FORWARD_TOKEN,
    },
    body: JSON.stringify({
      events: opens.map((o) => ({
        event_id: o.event_id,
        user_id: o.user_id,
        tracking_id: o.tracking_id,
        opened_at: new Date(o.opened_at).toISOString(),
        ip: o.ip,
        user_agent: o.user_agent,
      })),
    }),
    redirect: "manual", // Never carry the token to another address.
    signal: AbortSignal.timeout(timeout),
  });
  if (!response.ok) throw new Error(`status ${response.status}`);
  const { done } = await response.json();
  if (!Array.isArray(done)) throw new Error("no list of ids");
  return new Set(done);
}

/** Send one batch and record the outcome. True if the app took all of it. */
async function deliver(env, opens, timeout, stored) {
  let done = new Set();
  try {
    done = await post(env, opens, timeout);
  } catch (error) {
    console.warn("The app did not take the opens:", error.name, error.message);
  }
  if (!stored) return done.size === opens.length;

  const taken = opens.filter((o) => done.has(o.event_id));
  const left = opens.filter((o) => !done.has(o.event_id));
  const now = Date.now();
  if (left.length) await markFailed(env.DB, left, now);
  if (taken.length) {
    await markDelivered(env.DB, taken, now);
    await endBackoff(env.DB, now);
  }
  return left.length === 0;
}

/** The first try, straight after the pixel was loaded. */
export async function forwardNew(env, open, { stored }) {
  if (!configured(env)) return;
  try {
    await deliver(env, [open], IMMEDIATE_TIMEOUT_MS, stored);
  } catch (error) {
    // The open is still in D1, where the cron will find it.
    console.error("Could not record a delivery:", error.name);
  }
}

export async function forwardDue(env) {
  if (!configured(env)) return;
  for (let batch = 0; batch < BATCHES; batch += 1) {
    const opens = await dueOpens(env.DB, Date.now(), BATCH_SIZE);
    if (!opens.length) return;
    if (!(await deliver(env, opens, CRON_TIMEOUT_MS, true))) return;
    if (opens.length < BATCH_SIZE) return;
  }
}

export async function pingLegacyHost(env) {
  if (!env.LEGACY_KEEPALIVE_URL) return;
  try {
    const response = await fetch(`${withoutSlash(env.LEGACY_KEEPALIVE_URL)}/health`, {
      signal: AbortSignal.timeout(PING_TIMEOUT_MS),
    });
    await response.body?.cancel();
    if (!response.ok) console.warn("Keep-alive ping got status", response.status);
  } catch (error) {
    console.warn("Keep-alive ping failed:", error.name);
  }
}
