import { createExecutionContext, createScheduledController, waitOnExecutionContext } from "cloudflare:test";
import { env } from "cloudflare:workers";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import worker from "../src/index.js";

const APP = "https://app.example.com";
const OLD = "https://old-app.example.com";
const TOKEN = crypto.randomUUID(); // A throwaway value, never a real one.
const ID = "3f2b8c1e-9a4d-4c7b-8f21-0a5d6e7b9c10";
const START = Date.UTC(2026, 0, 15, 12, 2, 0);
const SECOND = 1000;
const MINUTE = 60 * SECOND;
const DAY = 24 * 60 * MINUTE;

let app; // What the fake app does, and what it has been sent.

beforeEach(async () => {
  await env.DB.prepare("DELETE FROM events").run();
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(START);
  app = { up: true, posts: [], gets: [], answer: (events) => events.map((e) => e.event_id) };
  vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init = {}) => {
    if ((init.method ?? "GET") === "GET") {
      app.gets.push(String(url));
      return new Response("ok");
    }
    const events = JSON.parse(init.body).events;
    app.posts.push({ url: String(url), headers: new Headers(init.headers), events });
    if (!app.up) throw new TypeError("connection refused");
    return Response.json({ done: app.answer(events) });
  });
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

const settings = (extra = {}) => ({
  DB: env.DB,
  APP_URL: APP,
  TRACKING_FORWARD_TOKEN: TOKEN,
  ...extra,
});

async function request(path, { method = "GET", headers = {}, bindings = settings() } = {}) {
  const ctx = createExecutionContext();
  const response = await worker.fetch(
    new Request(`https://track.example.com${path}`, { method, headers }),
    bindings,
    ctx,
  );
  await waitOnExecutionContext(ctx);
  return response;
}

const open = (options, id = ID, user = 7) => request(`/track/${user}/${id}.gif`, options);

async function cron(expression = "*/5 * * * *", bindings = settings()) {
  const ctx = createExecutionContext();
  const controller = createScheduledController({ cron: expression, scheduledTime: Date.now() });
  await worker.scheduled(controller, bindings, ctx);
  await waitOnExecutionContext(ctx);
}

const later = (ms) => vi.setSystemTime(Date.now() + ms);
const rows = async () =>
  (await env.DB.prepare("SELECT * FROM events ORDER BY opened_at").all()).results;

const brokenDatabase = {
  prepare: () => {
    throw new Error("D1_ERROR");
  },
};

async function expectImage(response) {
  expect(response.status).toBe(200);
  expect(response.headers.get("content-type")).toBe("image/gif");
  expect(response.headers.get("cache-control")).toContain("no-store");
  const bytes = new Uint8Array(await response.arrayBuffer());
  expect(new TextDecoder().decode(bytes.slice(0, 6))).toBe("GIF89a");
}

describe("the pixel", () => {
  it("returns the image and records the open", async () => {
    await expectImage(
      await open({
        headers: { "CF-Connecting-IP": "203.0.113.9", "User-Agent": "u".repeat(900) },
      }),
    );

    const [row] = await rows();
    expect(row).toMatchObject({
      user_id: 7,
      tracking_id: ID,
      opened_at: START,
      ip: "203.0.113.9",
    });
    expect(row.user_agent).toHaveLength(512);
    expect(row.event_id).toMatch(/^[0-9a-f-]{36}$/);
  });

  it("returns the image when D1 fails, and offers the open straight to the app", async () => {
    await expectImage(await open({ bindings: settings({ DB: brokenDatabase }) }));

    expect(app.posts).toHaveLength(1);
    expect(app.posts[0].events[0]).toMatchObject({ tracking_id: ID, user_id: 7 });
  });

  it("returns the image when both D1 and the app fail", async () => {
    app.up = false;

    await expectImage(await open({ bindings: settings({ DB: brokenDatabase }) }));
  });

  it("answers HEAD without recording anything", async () => {
    const response = await open({ method: "HEAD" });

    expect(response.status).toBe(200);
    expect(response.headers.get("content-type")).toBe("image/gif");
    expect(await response.text()).toBe("");
    expect(await rows()).toEqual([]);
    expect(app.posts).toEqual([]);
  });

  it.each([
    "/",
    "/track",
    `/track/0/${ID}.gif`,
    `/track/-1/${ID}.gif`,
    `/track/07/${ID}.gif`,
    `/track/2147483648/${ID}.gif`,
    `/track/abc/${ID}.gif`,
    "/track/7/not-a-uuid.gif",
    `/track/7/${ID}`,
    `/track/7/${ID}.png`,
    `/track/7/${ID}.gif/extra`,
    `/track/7/${ID.toUpperCase()}.gif`,
    `/x/track/7/${ID}.gif`,
  ])("answers 404 for %s without writing", async (path) => {
    expect((await request(path)).status).toBe(404);
    expect(await rows()).toEqual([]);
    expect(app.posts).toEqual([]);
  });

  it("refuses other methods", async () => {
    expect((await open({ method: "POST" })).status).toBe(405);
    expect(await rows()).toEqual([]);
  });

  it("stores at most one open per email in ten seconds", async () => {
    await open();
    later(9 * SECOND);
    await expectImage(await open());
    later(2 * SECOND);
    await open();

    expect((await rows()).map((r) => r.opened_at)).toEqual([START, START + 11 * SECOND]);
    expect(app.posts).toHaveLength(2);
  });

  it("stores at most fifty opens per email in a day", async () => {
    for (let i = 0; i < 53; i += 1) {
      await open();
      later(MINUTE);
    }
    expect(await rows()).toHaveLength(50);

    later(DAY);
    await open();
    expect(await rows()).toHaveLength(51);
  });

  it("counts the caps per email", async () => {
    await open();
    await open({}, crypto.randomUUID());

    expect(await rows()).toHaveLength(2);
  });
});

describe("forwarding", () => {
  it("sends a new open to the app and marks it delivered", async () => {
    await open({ headers: { "CF-Connecting-IP": "203.0.113.9", "User-Agent": "Mail" } });

    const [post] = app.posts;
    expect(post.url).toBe(`${APP}/internal/opens`);
    expect(post.headers.get("x-tracking-token")).toBe(TOKEN);
    const [row] = await rows();
    expect(post.events).toEqual([
      {
        event_id: row.event_id,
        user_id: 7,
        tracking_id: ID,
        opened_at: new Date(START).toISOString(),
        ip: "203.0.113.9",
        user_agent: "Mail",
      },
    ]);
    expect(row.delivered_at).toBe(START);
  });

  it("accepts a trailing slash on APP_URL", async () => {
    await open({ bindings: settings({ APP_URL: `${APP}/` }) });

    expect(app.posts[0].url).toBe(`${APP}/internal/opens`);
  });

  it("retries an open with its original time once the app is back", async () => {
    app.up = false;
    await open();
    expect((await rows())[0].delivered_at).toBeNull();

    later(5 * MINUTE);
    app.up = true;
    await cron();

    expect(app.posts.at(-1).events[0].opened_at).toBe(new Date(START).toISOString());
    expect((await rows())[0].delivered_at).toBe(START + 5 * MINUTE);
  });

  it("does not send a delivered open again", async () => {
    await open();
    later(5 * MINUTE);
    await cron();

    expect(app.posts).toHaveLength(1);
  });

  it("sends the same id when the cron overlaps the first attempt", async () => {
    const delivered = new Set();
    app.answer = (events) => events.map((e) => (delivered.add(e.event_id), e.event_id));
    const ctx = createExecutionContext();
    await worker.fetch(new Request(`https://t.example.com/track/7/${ID}.gif`), settings(), ctx);
    await Promise.all([cron(), waitOnExecutionContext(ctx)]);

    expect(delivered.size).toBe(1);
    expect(await rows()).toHaveLength(1);
    expect((await rows())[0].delivered_at).not.toBeNull();
  });

  it("keeps what the app did not confirm", async () => {
    app.up = false;
    await open();
    await open({}, crypto.randomUUID());
    app.up = true;
    app.answer = (events) => [events[0].event_id];

    await cron();

    expect((await rows()).filter((r) => r.delivered_at === null)).toHaveLength(1);
  });

  it.each([
    ["an error status", () => new Response("no", { status: 503 })],
    ["a redirect", () => new Response(null, { status: 302, headers: { location: OLD } })],
    ["a page instead of JSON", () => new Response("<html>")],
    ["JSON without a list", () => Response.json({ ok: true })],
  ])("treats %s as not delivered", async (_, reply) => {
    globalThis.fetch.mockImplementation(async () => reply());

    await open();

    const [row] = await rows();
    expect(row.delivered_at).toBeNull();
    expect(row.attempts).toBe(1);
    expect(globalThis.fetch.mock.calls[0][1].redirect).toBe("manual");
  });

  it("calls the app only when something is waiting", async () => {
    await cron();

    expect(app.posts).toEqual([]);
  });

  it("does nothing without an app address or token", async () => {
    await open({ bindings: { DB: env.DB } });
    await cron("*/5 * * * *", { DB: env.DB });

    expect(app.posts).toEqual([]);
    expect((await rows())[0]).toMatchObject({ delivered_at: null, attempts: 0 });
  });

  it("sends a backlog in batches, a bounded number per run", async () => {
    await backlog(320);

    await cron();

    expect(app.posts.map((p) => p.events.length)).toEqual([50, 50, 50, 50, 50]);
    later(5 * MINUTE);
    await cron();
    expect((await rows()).filter((r) => r.delivered_at === null)).toHaveLength(0);
  });

  it("stops a run at the first failed batch", async () => {
    await backlog(120);
    app.up = false;

    await cron();

    expect(app.posts).toHaveLength(1);
  });

  it("backs off an open that keeps failing but never drops it", async () => {
    app.up = false;
    await open();
    const waits = [];
    for (let i = 0; i < 12; i += 1) {
      later(31 * MINUTE);
      await cron();
      waits.push((await rows())[0].next_attempt_at - Date.now());
    }

    expect(waits.slice(0, 5)).toEqual([0, 10, 20, 30, 30].map((m) => m * MINUTE));
    expect(Math.max(...waits)).toBe(30 * MINUTE);
    later(30 * DAY);
    app.up = true;
    await cron();
    expect((await rows())[0].delivered_at).not.toBeNull();
  });

  it("retries backed-off opens promptly once the app answers again", async () => {
    app.up = false;
    await open();
    for (let i = 0; i < 4; i += 1) {
      later(31 * MINUTE);
      await cron();
    }
    app.up = true;
    later(MINUTE);
    await open({}, crypto.randomUUID());
    later(5 * MINUTE);
    await cron();

    expect((await rows()).filter((r) => r.delivered_at === null)).toHaveLength(0);
  });
});

describe("scheduled work", () => {
  it("deletes delivered opens after seven days and keeps undelivered ones", async () => {
    await open();
    app.up = false;
    await open({}, crypto.randomUUID());

    later(8 * DAY);
    vi.setSystemTime(Date.UTC(2026, 0, 23, 13, 0, 0)); // Clean-up runs on the hour.
    await cron();

    const left = await rows();
    expect(left).toHaveLength(1);
    expect(left[0].delivered_at).toBeNull();
  });

  it("keeps delivered opens for seven days", async () => {
    await open();

    vi.setSystemTime(Date.UTC(2026, 0, 21, 13, 0, 0));
    await cron();

    expect(await rows()).toHaveLength(1);
  });

  it("pings the old host every ten minutes when one is set", async () => {
    await cron("*/10 * * * *", settings({ LEGACY_KEEPALIVE_URL: `${OLD}/` }));

    expect(app.gets).toEqual([`${OLD}/health`]);
  });

  it("pings nothing when no old host is set", async () => {
    await cron("*/10 * * * *");

    expect(app.gets).toEqual([]);
  });

  it("survives the old host being down", async () => {
    globalThis.fetch.mockImplementation(async () => {
      throw new TypeError("refused");
    });

    await expect(
      cron("*/10 * * * *", settings({ LEGACY_KEEPALIVE_URL: OLD })),
    ).resolves.toBeUndefined();
  });
});

/** Undelivered rows, as if the app had been down. */
async function backlog(count) {
  const insert = env.DB.prepare(
    "INSERT INTO events (tracking_id, opened_at, event_id, user_id) VALUES (?, ?, ?, 7)",
  );
  await env.DB.batch(
    Array.from({ length: count }, (_, i) =>
      insert.bind(crypto.randomUUID(), START - count + i, crypto.randomUUID()),
    ),
  );
}

it("exports only its handlers, as the Workers runtime requires", async () => {
  expect(Object.keys(await import("../src/index.js"))).toEqual(["default"]);
});
