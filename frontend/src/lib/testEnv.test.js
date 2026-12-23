import { describe, expect, it } from "vitest";

describe("the test environment", () => {
  it("never points at a real backend, whatever the local env files say", () => {
    // Compared as booleans so a failure does not print what a local file holds.
    expect(import.meta.env.VITE_API_URL === "http://localhost:8000").toBe(true);
    expect(
      import.meta.env.VITE_TRACKING_PIXEL_URL === "http://localhost:8000/track/pixel"
    ).toBe(true);
  });
});
