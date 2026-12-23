import { describe, expect, it } from "vitest";

describe("the test environment", () => {
  it("never points at a real backend, whatever the local env files say", () => {
    // Compared as booleans so a failure does not print what a local file holds.
    expect(import.meta.env.VITE_API_URL === "").toBe(true);
  });
});
