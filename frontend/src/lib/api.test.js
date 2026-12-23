import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import * as api from "./api";

const fetchMock = vi.fn();

beforeEach(() => {
  fetchMock.mockReset();
  fetchMock.mockImplementation(async () =>
    Response.json({}, { headers: { "content-type": "application/json" } })
  );
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

const ROOT_PATHS = ["/auth/me", "/auth/logout", "/health"];

describe("the API paths", () => {
  test("are on this origin, under /api apart from sign-in and health", async () => {
    const calls = Object.values(api).filter((value) => typeof value === "function");
    for (const call of calls) {
      await call({});
    }

    expect(fetchMock.mock.calls.length).toBe(calls.length);
    for (const [url] of fetchMock.mock.calls) {
      const { origin, pathname } = new URL(url);
      expect(origin).toBe(window.location.origin);
      if (!ROOT_PATHS.includes(pathname)) expect(pathname).toMatch(/^\/api\//);
    }
  });
});
