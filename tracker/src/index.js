/**
 * The open-tracking pixel. It answers at once, keeps each open in D1 and hands
 * it to the app, retrying until the app confirms it, so opens are recorded even
 * while the app is asleep or down.
 */
import { forwardDue, forwardNew, pingLegacyHost } from "./forward.js";
import { deleteDelivered, saveOpen } from "./store.js";

export const FORWARD_CRON = "*/5 * * * *";
export const KEEPALIVE_CRON = "*/10 * * * *";

// The same path the app serves. The user id fits the app's integer column, and
// tracking ids are the lower-case UUIDs the app generates.
const PIXEL_PATH =
  /^\/track\/([1-9]\d{0,9})\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.gif$/;
const MAX_USER_ID = 2 ** 31 - 1;
const MAX_USER_AGENT = 512;
const MAX_IP = 45;
const DELIVERED_RETENTION_MS = 7 * 24 * 60 * 60 * 1000;

// A transparent 1x1 GIF, byte for byte the one the app serves.
const GIF = Uint8Array.from(
  atob("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAICRAEAOw=="),
  (character) => character.charCodeAt(0),
);

function pixel(method) {
  return new Response(method === "HEAD" ? null : GIF, {
    headers: {
      "Content-Type": "image/gif",
      "Content-Length": String(GIF.length),
      "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
      Pragma: "no-cache",
    },
  });
}

/** Never throws: the recipient already has the image. */
async function record(env, open) {
  let stored;
  try {
    stored = await saveOpen(env.DB, open);
  } catch (error) {
    console.error("Could not store an open:", error.name);
    // Nothing can retry it now, so this is the one chance to deliver it.
    await forwardNew(env, open, { stored: false });
    return;
  }
  if (stored) await forwardNew(env, open, { stored: true });
}

export default {
  async fetch(request, env, ctx) {
    const match = PIXEL_PATH.exec(new URL(request.url).pathname);
    const userId = match ? Number(match[1]) : 0;
    if (!match || userId > MAX_USER_ID) return new Response("Not found", { status: 404 });
    if (request.method !== "GET" && request.method !== "HEAD") {
      return new Response("Method not allowed", { status: 405, headers: { Allow: "GET, HEAD" } });
    }
    if (request.method === "GET") {
      const header = (name, length) => request.headers.get(name)?.slice(0, length) ?? null;
      ctx.waitUntil(
        record(env, {
          event_id: crypto.randomUUID(),
          user_id: userId,
          tracking_id: match[2],
          opened_at: Date.now(),
          ip: header("CF-Connecting-IP", MAX_IP),
          user_agent: header("User-Agent", MAX_USER_AGENT),
        }),
      );
    }
    return pixel(request.method);
  },

  async scheduled(controller, env) {
    if (controller.cron === KEEPALIVE_CRON) {
      await pingLegacyHost(env);
      return;
    }
    if (controller.cron !== FORWARD_CRON) return;
    try {
      await forwardDue(env);
    } finally {
      // Once an hour is plenty, and each run reads the whole table.
      if (new Date(controller.scheduledTime).getUTCMinutes() === 0) {
        await deleteDelivered(env.DB, Date.now() - DELIVERED_RETENTION_MS);
      }
    }
  },
};
