import React from "react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";

import RecentOpens from "./RecentOpens";

vi.mock("@/lib/api", () => ({ fetchRecentOpens: vi.fn() }));

import { fetchRecentOpens } from "@/lib/api";

const OPENED_AT = "2026-01-15T12:00:00+00:00";
const open = (fields = {}) => ({
  email_id: 1,
  contact_name: "Ada Lovelace",
  company: "Acme",
  email_type: "MAIN",
  first_opened_at: OPENED_AT,
  last_opened_at: OPENED_AT,
  open_count: 3,
  ...fields,
});
const answer = (...rows) => fetchRecentOpens.mockResolvedValue({ recent_opens: rows });

let visibility = "visible";

const setVisibility = (state) =>
  act(async () => {
    visibility = state;
    document.dispatchEvent(new Event("visibilitychange"));
  });
const wait = (ms) => act(() => vi.advanceTimersByTimeAsync(ms));
const show = async () => {
  const view = render(<RecentOpens />);
  await wait(0);
  return view;
};

beforeEach(() => {
  visibility = "visible";
  vi.spyOn(document, "visibilityState", "get").mockImplementation(() => visibility);
  vi.useFakeTimers();
  fetchRecentOpens.mockReset();
  answer(open());
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("RecentOpens", () => {
  test("lists who opened, when in local time, and how often", async () => {
    await show();

    expect(screen.getByText("Ada Lovelace")).toBeInTheDocument();
    expect(screen.getByText("Acme")).toBeInTheDocument();
    expect(screen.getByText("3")).toBeInTheDocument();
    expect(screen.getByText(new Date(OPENED_AT).toLocaleString())).toBeInTheDocument();
    expect(screen.getByText(/Apple Mail/)).toBeInTheDocument();
  });

  test("marks follow-ups", async () => {
    answer(open({ email_type: "FOLLOW_UP" }));

    await show();

    expect(screen.getByText("Follow-up")).toBeInTheDocument();
  });

  test("shows a loading state until the first answer", async () => {
    fetchRecentOpens.mockReturnValue(new Promise(() => {}));

    await show();

    expect(screen.getByRole("status")).toHaveAccessibleName("Loading recent opens");
  });

  test("says when nothing has been opened", async () => {
    answer();

    await show();

    expect(screen.getByText("No opens yet.")).toBeInTheDocument();
  });

  test("offers a retry when the first load fails", async () => {
    fetchRecentOpens.mockRejectedValueOnce(new Error("boom"));
    await show();
    expect(screen.getByText("Couldn't load recent opens.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await wait(0);

    expect(screen.getByText("Ada Lovelace")).toBeInTheDocument();
  });

  test("refreshes every 30 seconds without going back to loading", async () => {
    await show();
    fetchRecentOpens.mockReturnValue(new Promise(() => {}));

    await wait(29_000);
    expect(fetchRecentOpens).toHaveBeenCalledTimes(1);
    await wait(1_000);

    expect(fetchRecentOpens).toHaveBeenCalledTimes(2);
    expect(screen.getByText("Ada Lovelace")).toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();

    // A slow request is not doubled up.
    await wait(60_000);
    expect(fetchRecentOpens).toHaveBeenCalledTimes(2);
  });

  test("keeps the list when a refresh fails, and recovers", async () => {
    await show();
    fetchRecentOpens.mockRejectedValueOnce(new Error("boom"));

    await wait(30_000);
    expect(screen.getByText("Ada Lovelace")).toBeInTheDocument();
    expect(screen.getByText(/Couldn't refresh/)).toBeInTheDocument();

    await wait(30_000);
    expect(screen.queryByText(/Couldn't refresh/)).not.toBeInTheDocument();
  });

  test("polls only while the tab is visible", async () => {
    await show();

    await setVisibility("hidden");
    await wait(120_000);
    expect(fetchRecentOpens).toHaveBeenCalledTimes(1);

    await setVisibility("visible");
    expect(fetchRecentOpens).toHaveBeenCalledTimes(2);
    await wait(30_000);
    expect(fetchRecentOpens).toHaveBeenCalledTimes(3);
  });

  test("does not load in a hidden tab until it is shown", async () => {
    visibility = "hidden";
    await show();
    expect(fetchRecentOpens).not.toHaveBeenCalled();

    await setVisibility("visible");

    expect(screen.getByText("Ada Lovelace")).toBeInTheDocument();
  });

  test("stops polling when it is removed", async () => {
    const view = await show();

    view.unmount();
    await setVisibility("visible");
    await wait(120_000);

    expect(fetchRecentOpens).toHaveBeenCalledTimes(1);
    expect(vi.getTimerCount()).toBe(0);
  });
});
