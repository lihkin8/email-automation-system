import React, { Suspense, lazy } from "react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

import ErrorBoundary from "./ErrorBoundary";

const reload = vi.fn();

beforeEach(() => {
  // React logs every error a boundary catches.
  vi.spyOn(console, "error").mockImplementation(() => {});
  vi.stubGlobal("location", { reload });
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function renderLazyPage(load) {
  const Page = lazy(load);
  render(
    <ErrorBoundary>
      <Suspense fallback={<p>Loading page</p>}>
        <Page />
      </Suspense>
    </ErrorBoundary>
  );
}

describe("ErrorBoundary", () => {
  test("shows the page once it has loaded", async () => {
    renderLazyPage(async () => ({ default: () => <p>The page</p> }));

    expect(screen.getByText("Loading page")).toBeInTheDocument();
    expect(await screen.findByText("The page")).toBeInTheDocument();
  });

  test.each([
    "Failed to fetch dynamically imported module: http://x/assets/Page-1.js",
    "error loading dynamically imported module: http://x/assets/Page-1.js",
    "Importing a module script failed.",
    "Unable to preload CSS for /assets/Page-1.css",
  ])("offers a reload when a page's file is gone: %s", async (message) => {
    renderLazyPage(() => Promise.reject(new TypeError(message)));

    expect(await screen.findByRole("alert")).toHaveTextContent(/app was updated/i);
    fireEvent.click(screen.getByRole("button", { name: /reload/i }));
    expect(reload).toHaveBeenCalled();
  });

  test("says that something broke for any other error", async () => {
    renderLazyPage(() => Promise.reject(new Error("boom")));

    expect(await screen.findByRole("alert")).toHaveTextContent(/something went wrong/i);
    expect(screen.getByRole("button", { name: /reload/i })).toBeInTheDocument();
  });
});
