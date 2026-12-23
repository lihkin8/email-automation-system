import React from "react";
import { describe, test, expect, beforeEach, afterEach, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

import CampaignsPage from "./CampaignsPage";

vi.mock("@/lib/api", () => ({
  listCampaigns: vi.fn(),
  listTemplates: vi.fn(),
  listContactLists: vi.fn(),
  createCampaign: vi.fn(),
  getCampaignPreview: vi.fn(),
  getCampaignMetrics: vi.fn(),
  getCampaignUnopened: vi.fn(),
  getSendProgress: vi.fn(),
  sendCampaign: vi.fn(),
  updateCampaign: vi.fn(),
  runCampaignFollowUps: vi.fn(),
  deleteCampaign: vi.fn(),
}));

vi.mock("sonner", () => ({
  toast: {
    loading: vi.fn(() => "tid"),
    success: vi.fn(),
    error: vi.fn(),
    promise: vi.fn(),
  },
}));

vi.mock("canvas-confetti", () => ({ default: vi.fn() }));

import {
  listCampaigns,
  listTemplates,
  listContactLists,
  getCampaignPreview,
  getCampaignMetrics,
  getCampaignUnopened,
  getSendProgress,
  sendCampaign,
  updateCampaign,
  createCampaign,
  runCampaignFollowUps,
} from "@/lib/api";
import { toast } from "sonner";
import confetti from "canvas-confetti";

describe("CampaignsPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  test("renders the page and lists campaigns", async () => {
    listCampaigns.mockResolvedValue([
      {
        id: 1,
        name: "C1",
        template_id: 10,
        contact_list_id: 20,
        follow_up_template_id: null,
        follow_up_days: 5,
        created_at: "2026-04-04T12:00:00",
      },
    ]);
    listTemplates.mockResolvedValue([{ id: 10, name: "T1" }]);
    listContactLists.mockResolvedValue([{ id: 20, name: "L1" }]);

    render(<CampaignsPage />);

    await waitFor(() => {
      expect(screen.getByText("Campaigns")).toBeInTheDocument();
    });
    await waitFor(() => {
      expect(listCampaigns).toHaveBeenCalled();
      expect(screen.getAllByText("Create campaign").length).toBeGreaterThan(0);
      expect(screen.getByText("C1")).toBeInTheDocument();
    });
  });

  test("renders preview as a centered dialog with sanitized html", async () => {
    listCampaigns.mockResolvedValue([
      {
        id: 1,
        name: "C1",
        template_id: 10,
        contact_list_id: 20,
        follow_up_template_id: null,
        follow_up_days: 5,
        created_at: "2026-04-04T12:00:00",
      },
    ]);
    listTemplates.mockResolvedValue([{ id: 10, name: "T1" }]);
    listContactLists.mockResolvedValue([{ id: 20, name: "L1" }]);
    getCampaignPreview.mockResolvedValue({
      campaign_id: 1,
      sample_contact: { name: "Jane", email: "jane@example.com", company: "Acme" },
      subject_rendered: "Hi Jane",
      body_html_rendered: '<p>Hello</p><img src="x" onerror="alert(1)" />',
      resolved_variables: { first_name: "Jane" },
    });
    getCampaignMetrics.mockResolvedValue({
      sent_main_count: 0,
      opened_main_count: 0,
      open_rate_pct: 0,
    });
    getCampaignUnopened.mockResolvedValue([]);

    render(<CampaignsPage />);

    fireEvent.click(await screen.findByRole("button", { name: /preview/i }));

    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveClass("max-w-5xl");
    expect(within(dialog).getByText("Hi Jane")).toBeInTheDocument();
    const frame = within(dialog).getByTitle("Email preview");
    expect(frame).toHaveAttribute("sandbox", "");
    expect(frame.getAttribute("srcdoc")).toContain("<p>Hello</p>");
    expect(frame.getAttribute("srcdoc")).not.toContain("onerror");
  });
});

const campaign = (overrides = {}) => ({
  id: 1,
  name: "C1",
  template_id: 10,
  contact_list_id: 20,
  follow_up_template_id: null,
  follow_up_days: 5,
  auto_follow_up: false,
  status: "DRAFT",
  created_at: "2026-04-04T12:00:00",
  ...overrides,
});

const progress = (overrides = {}) => ({
  campaign_id: 1,
  status: "RUNNING",
  total: 3,
  pending: 2,
  sending: 0,
  sent: 1,
  failed: 0,
  follow_ups_pending: 0,
  reason: null,
  ...overrides,
});

const done = progress({ status: "COMPLETED", pending: 0, sent: 3 });

function serve(...campaigns) {
  listCampaigns.mockResolvedValue(campaigns);
  listTemplates.mockResolvedValue([
    { id: 10, name: "T1" },
    { id: 11, name: "Nudge" },
  ]);
  listContactLists.mockResolvedValue([{ id: 20, name: "L1" }]);
  getCampaignPreview.mockResolvedValue({
    sample_contact: { name: "Jane", email: "jane@example.com", company: "Acme" },
    subject_rendered: "Hi Jane",
    body_html_rendered: "<p>Hello</p>",
  });
  getCampaignMetrics.mockResolvedValue({
    sent_main_count: 0,
    opened_main_count: 0,
    open_rate_pct: 0,
  });
  getCampaignUnopened.mockResolvedValue([]);
}

async function openDialog() {
  render(<CampaignsPage />);
  fireEvent.click(await screen.findByRole("button", { name: /preview/i }));
  return screen.findByRole("dialog");
}

const tick = (ms) => act(() => vi.advanceTimersByTimeAsync(ms));

describe("CampaignsPage sending", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    toast.loading.mockReturnValue("tid");
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  test("shows each campaign's status", async () => {
    serve(campaign({ status: "PAUSED" }));

    render(<CampaignsPage />);

    expect(await screen.findByText("Paused")).toBeInTheDocument();
  });

  test("sending queues the emails and says so without celebrating yet", async () => {
    serve(campaign());
    getSendProgress.mockResolvedValue(progress({ status: "DRAFT", total: 0, pending: 0, sent: 0 }));
    sendCampaign.mockResolvedValue({ campaign_id: 1, queued: 2, skipped: 1 });
    const dialog = await openDialog();

    fireEvent.click(within(dialog).getByRole("button", { name: /send campaign/i }));

    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(
        "Queued 2 emails · 1 already emailed or repeated",
        { id: "tid" }
      )
    );
    expect(sendCampaign).toHaveBeenCalledWith(1);
    expect(confetti).not.toHaveBeenCalled();
  });

  test("shows progress after a reload, polls every 2 seconds and stops when finished", async () => {
    serve(campaign({ status: "RUNNING" }));
    getSendProgress
      .mockResolvedValueOnce(progress())
      .mockResolvedValueOnce(progress({ pending: 1, sent: 2 }))
      .mockResolvedValue(done);

    const dialog = await openDialog();
    expect(await within(dialog).findByText(/Sent 1 of 3/)).toBeInTheDocument();
    expect(sendCampaign).not.toHaveBeenCalled();

    await tick(2000);
    expect(within(dialog).getByText(/Sent 2 of 3/)).toBeInTheDocument();
    await tick(2000);
    expect(within(dialog).getByText(/Sent 3 of 3/)).toBeInTheDocument();
    expect(confetti).toHaveBeenCalled();

    await tick(10000);
    expect(getSendProgress).toHaveBeenCalledTimes(3);
  });

  test("stops polling when the dialog closes", async () => {
    serve(campaign({ status: "RUNNING" }));
    getSendProgress.mockResolvedValue(progress());
    const dialog = await openDialog();
    await within(dialog).findByText(/Sent 1 of 3/);

    fireEvent.click(within(dialog).getAllByRole("button", { name: /close/i })[0]);
    const calls = getSendProgress.mock.calls.length;
    await tick(10000);

    expect(getSendProgress).toHaveBeenCalledTimes(calls);
  });

  test("explains why sending stopped and can resume", async () => {
    serve(campaign({ status: "PAUSED" }));
    getSendProgress.mockResolvedValue(
      progress({ status: "PAUSED", reason: "Reconnect Gmail in Settings, then resume." })
    );
    sendCampaign.mockResolvedValue({ campaign_id: 1, queued: 0, skipped: 3 });
    const dialog = await openDialog();

    expect(await within(dialog).findByText(/Reconnect Gmail/)).toBeInTheDocument();
    await tick(10000);
    expect(getSendProgress).toHaveBeenCalledTimes(1);

    fireEvent.click(within(dialog).getByRole("button", { name: /resume/i }));

    await waitFor(() => expect(sendCampaign).toHaveBeenCalledWith(1));
    expect(toast.success).toHaveBeenCalledWith("Campaign resumed", { id: "tid" });
  });

  test("pauses a running campaign", async () => {
    serve(campaign({ status: "RUNNING" }));
    getSendProgress.mockResolvedValue(progress());
    updateCampaign.mockResolvedValue(campaign({ status: "PAUSED" }));
    const dialog = await openDialog();

    fireEvent.click(within(dialog).getByRole("button", { name: /pause/i }));

    await waitFor(() => expect(updateCampaign).toHaveBeenCalledWith(1, { status: "PAUSED" }));
  });

  test("turns automatic follow-ups on for an existing campaign, off by default", async () => {
    serve(campaign({ status: "COMPLETED", follow_up_template_id: 11 }));
    getSendProgress.mockResolvedValue(done);
    updateCampaign.mockResolvedValue({});
    const dialog = await openDialog();

    const toggle = within(dialog).getByRole("checkbox", { name: /follow-ups automatically/i });
    expect(toggle).not.toBeChecked();
    expect(within(dialog).getByText(/including people emailed earlier/i)).toBeInTheDocument();
    fireEvent.click(toggle);

    await waitFor(() =>
      expect(updateCampaign).toHaveBeenCalledWith(1, { auto_follow_up: true })
    );
  });

  test("still runs follow-ups by hand", async () => {
    serve(campaign({ status: "COMPLETED", follow_up_template_id: 11 }));
    getSendProgress.mockResolvedValue(done);
    runCampaignFollowUps.mockResolvedValue({ campaign_id: 1, queued: 1 });
    const dialog = await openDialog();

    fireEvent.click(within(dialog).getByRole("button", { name: /run follow-ups/i }));

    await waitFor(() => expect(runCampaignFollowUps).toHaveBeenCalledWith(1));
    expect(toast.success).toHaveBeenCalledWith("Queued 1 follow-up", { id: "tid" });
  });

  test("hides the automatic follow-up choice without a follow-up template", async () => {
    serve();
    createCampaign.mockResolvedValue({ name: "New" });
    render(<CampaignsPage />);
    await screen.findByText(/no campaigns yet/i);

    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  });
});
