import React, { useEffect, useState } from "react";
import {
  Eye,
  MoreHorizontal,
  Pause,
  Play,
  Plus,
  Repeat2,
  Send,
  Trash2,
} from "lucide-react";

import {
  createCampaign,
  deleteCampaign,
  getCampaignMetrics,
  getCampaignPreview,
  getCampaignUnopened,
  listCampaigns,
  listContactLists,
  listTemplates,
  runCampaignFollowUps,
  sendCampaign,
  updateCampaign,
} from "@/lib/api";
import { sanitizeHtml } from "@/lib/sanitizeHtml";
import { fireConfetti, useAction } from "@/lib/useAction";
import { useSendProgress } from "@/lib/useSendProgress";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";

const NONE_TEMPLATE = "__none__";
const STATUS = {
  DRAFT: { label: "Draft", variant: "outline" },
  RUNNING: { label: "Sending", variant: "info" },
  PAUSED: { label: "Paused", variant: "warning" },
  COMPLETED: { label: "Completed", variant: "success" },
};
const TABLE_REFRESH_MS = 5000;

const plural = (count, word) => `${count} ${word}${count === 1 ? "" : "s"}`;
const canFollowUp = (campaign) =>
  Boolean(campaign.follow_up_template_id) &&
  (campaign.status === "RUNNING" || campaign.status === "COMPLETED");

export default function CampaignsPage() {
  const [campaigns, setCampaigns] = useState([]);
  const [templates, setTemplates] = useState([]);
  const [contactLists, setContactLists] = useState([]);
  const [loading, setLoading] = useState(true);
  const [fetchError, setFetchError] = useState(null);

  const [previewCampaign, setPreviewCampaign] = useState(null);
  const [preview, setPreview] = useState(null);
  const [metrics, setMetrics] = useState(null);
  const [unopened, setUnopened] = useState([]);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState(null);

  const [deleteTarget, setDeleteTarget] = useState(null);

  const [form, setForm] = useState({
    name: "",
    template_id: "",
    contact_list_id: "",
    follow_up_template_id: "",
    follow_up_days: 5,
    auto_follow_up: false,
  });
  // Bumped after anything that changes a queue, to start polling again.
  const [refreshKey, setRefreshKey] = useState(0);

  const refreshCampaigns = async () => {
    const data = await listCampaigns();
    setCampaigns(data);
    return data;
  };

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setLoading(true);
      setFetchError(null);
      try {
        const [cs, ts, ls] = await Promise.all([
          listCampaigns(),
          listTemplates(),
          listContactLists(),
        ]);
        if (cancelled) return;
        setCampaigns(cs);
        setTemplates(ts);
        setContactLists(ls);
      } catch (err) {
        if (cancelled) return;
        setFetchError(err.message ?? "Failed to load campaigns");
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!previewCampaign) {
      setPreview(null);
      setMetrics(null);
      setUnopened([]);
      return;
    }
    let cancelled = false;
    (async () => {
      setPreviewLoading(true);
      setPreviewError(null);
      try {
        const [p, m, u] = await Promise.all([
          getCampaignPreview(previewCampaign.id),
          getCampaignMetrics(previewCampaign.id),
          getCampaignUnopened(previewCampaign.id),
        ]);
        if (cancelled) return;
        setPreview(p);
        setMetrics(m);
        setUnopened(u);
      } catch (err) {
        if (cancelled) return;
        setPreviewError(err.message ?? "Couldn't load preview");
      } finally {
        if (!cancelled) setPreviewLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [previewCampaign]);

  const anySending = campaigns.some((c) => c.status === "RUNNING");
  useEffect(() => {
    if (!anySending) return undefined;
    const timer = setInterval(() => {
      listCampaigns().then(setCampaigns, () => {});
    }, TABLE_REFRESH_MS);
    return () => clearInterval(timer);
  }, [anySending]);

  const refreshResults = async (id) => {
    try {
      const [m, u] = await Promise.all([
        getCampaignMetrics(id),
        getCampaignUnopened(id),
      ]);
      setMetrics(m);
      setUnopened(u);
    } catch {
      /* The numbers on screen stay as they were. */
    }
  };

  const progress = useSendProgress(
    previewCampaign?.id,
    refreshKey,
    async (finished) => {
      if (finished.status === "COMPLETED" && finished.sent > 0) fireConfetti();
      await refreshCampaigns().catch(() => {});
      await refreshResults(finished.campaign_id);
    }
  );

  const afterQueueChange = async () => {
    setRefreshKey((key) => key + 1);
    await refreshCampaigns().catch(() => {});
  };

  const { run: doCreate, isPending: creating } = useAction(
    () => {
      const payload = {
        name: form.name,
        template_id: Number(form.template_id),
        contact_list_id: Number(form.contact_list_id),
        follow_up_template_id:
          form.follow_up_template_id && form.follow_up_template_id !== NONE_TEMPLATE
            ? Number(form.follow_up_template_id)
            : null,
        follow_up_days: Number(form.follow_up_days),
      };
      payload.auto_follow_up =
        payload.follow_up_template_id !== null && form.auto_follow_up;
      return createCampaign(payload);
    },
    {
      loading: "Creating campaign...",
      success: (c) => `Campaign "${c.name}" created`,
      onSuccess: async () => {
        await refreshCampaigns();
        setForm((f) => ({ ...f, name: "", auto_follow_up: false }));
      },
    }
  );

  const { run: doSend, isPending: sending } = useAction(
    (id) => sendCampaign(id),
    {
      loading: "Queueing emails...",
      success: ({ queued, skipped }) =>
        `${queued ? `Queued ${plural(queued, "email")}` : "Nothing new to send"}${
          skipped ? ` · ${skipped} already emailed or repeated` : ""
        }`,
      onSuccess: afterQueueChange,
    }
  );

  const { run: doResume, isPending: resuming } = useAction(
    (id) => sendCampaign(id),
    {
      loading: "Resuming...",
      success: "Campaign resumed",
      onSuccess: afterQueueChange,
    }
  );

  const { run: doPause, isPending: pausing } = useAction(
    (id) => updateCampaign(id, { status: "PAUSED" }),
    {
      loading: "Pausing...",
      success: "Campaign paused",
      onSuccess: afterQueueChange,
    }
  );

  const { run: doFollowUps, isPending: followingUp } = useAction(
    (id) => runCampaignFollowUps(id),
    {
      loading: "Queueing follow-ups...",
      success: ({ queued }) =>
        queued ? `Queued ${plural(queued, "follow-up")}` : "No follow-ups are due yet",
      onSuccess: afterQueueChange,
    }
  );

  const { run: doAutoFollowUp, isPending: savingAuto } = useAction(
    ({ id, enabled }) => updateCampaign(id, { auto_follow_up: enabled }),
    {
      loading: "Saving...",
      success: (c) =>
        c?.auto_follow_up ? "Automatic follow-ups on" : "Automatic follow-ups saved",
      onSuccess: () => refreshCampaigns().catch(() => {}),
    }
  );

  const { run: doDelete, isPending: deleting } = useAction(
    () => deleteCampaign(deleteTarget.id),
    {
      loading: "Deleting campaign...",
      success: "Campaign deleted",
      onSuccess: async () => {
        const cs = await refreshCampaigns();
        if (previewCampaign?.id === deleteTarget.id) {
          setPreviewCampaign(null);
        }
        setDeleteTarget(null);
        return cs;
      },
    }
  );

  const current =
    campaigns.find((c) => c.id === previewCampaign?.id) ?? previewCampaign;
  const paused = current?.status === "PAUSED";
  const pausable =
    current?.status === "RUNNING" ||
    (!paused && (progress?.follow_ups_pending ?? 0) > 0);

  return (
    <div className="space-y-6">
      <header className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Campaigns</h1>
          <p className="text-sm text-muted-foreground">
            Pair a template with a contact list and send.
          </p>
        </div>
      </header>

      {fetchError ? (
        <Alert variant="destructive">
          <AlertTitle>Couldn't load campaigns</AlertTitle>
          <AlertDescription>{fetchError}</AlertDescription>
        </Alert>
      ) : null}

      <Card>
        <CardHeader>
          <CardTitle className="text-lg">Create campaign</CardTitle>
          <CardDescription>
            We'll combine the template, list, and (optional) follow-up into a
            single campaign you can send.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div className="grid gap-4 md:grid-cols-2">
            <FormField label="Name">
              <Input
                value={form.name}
                onChange={(e) =>
                  setForm((f) => ({ ...f, name: e.target.value }))
                }
                placeholder="e.g. Spring SWE outreach"
              />
            </FormField>
            <FormField label="Template">
              <Select
                value={form.template_id ? String(form.template_id) : ""}
                onValueChange={(v) =>
                  setForm((f) => ({ ...f, template_id: v }))
                }
              >
                <SelectTrigger>
                  <SelectValue placeholder="Pick a template" />
                </SelectTrigger>
                <SelectContent>
                  {templates.map((t) => (
                    <SelectItem key={t.id} value={String(t.id)}>
                      {t.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </FormField>
            <FormField label="Contact list">
              <Select
                value={form.contact_list_id ? String(form.contact_list_id) : ""}
                onValueChange={(v) =>
                  setForm((f) => ({ ...f, contact_list_id: v }))
                }
              >
                <SelectTrigger>
                  <SelectValue placeholder="Pick a list" />
                </SelectTrigger>
                <SelectContent>
                  {contactLists.map((l) => (
                    <SelectItem key={l.id} value={String(l.id)}>
                      {l.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </FormField>
            <FormField label="Follow-up template (optional)">
              <Select
                value={
                  form.follow_up_template_id
                    ? String(form.follow_up_template_id)
                    : NONE_TEMPLATE
                }
                onValueChange={(v) =>
                  setForm((f) => ({
                    ...f,
                    follow_up_template_id: v === NONE_TEMPLATE ? "" : v,
                  }))
                }
              >
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={NONE_TEMPLATE}>None</SelectItem>
                  {templates.map((t) => (
                    <SelectItem key={t.id} value={String(t.id)}>
                      {t.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </FormField>
            <FormField label="Follow-up after (days)">
              <Input
                type="number"
                min={1}
                max={30}
                value={form.follow_up_days}
                onChange={(e) =>
                  setForm((f) => ({ ...f, follow_up_days: e.target.value }))
                }
              />
            </FormField>
            {form.follow_up_template_id ? (
              <div className="md:col-span-2">
                <AutoFollowUpToggle
                  days={form.follow_up_days}
                  checked={form.auto_follow_up}
                  onChange={(enabled) =>
                    setForm((f) => ({ ...f, auto_follow_up: enabled }))
                  }
                />
              </div>
            ) : null}
            <div className="flex items-end">
              <Button
                onClick={() => doCreate()}
                loading={creating}
                disabled={
                  creating ||
                  !form.name.trim() ||
                  !form.template_id ||
                  !form.contact_list_id
                }
              >
                <Plus />
                Create campaign
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>

      <section>
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-base font-semibold">Your campaigns</h2>
        </div>
        {loading ? (
          <Skeleton className="h-48 w-full rounded-lg" />
        ) : campaigns.length === 0 ? (
          <Card>
            <CardContent className="py-10 text-center text-sm text-muted-foreground">
              No campaigns yet. Create your first above.
            </CardContent>
          </Card>
        ) : (
          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Name</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Template</TableHead>
                  <TableHead>Contact list</TableHead>
                  <TableHead>Follow-up</TableHead>
                  <TableHead>Created</TableHead>
                  <TableHead className="w-12 text-right">Actions</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {campaigns.map((c) => {
                  const template = templates.find((t) => t.id === c.template_id);
                  const list = contactLists.find(
                    (l) => l.id === c.contact_list_id
                  );
                  const followTemplate = templates.find(
                    (t) => t.id === c.follow_up_template_id
                  );
                  return (
                    <TableRow key={c.id}>
                      <TableCell className="font-medium text-foreground">
                        {c.name}
                      </TableCell>
                      <TableCell>
                        <StatusBadge status={c.status} />
                      </TableCell>
                      <TableCell className="text-muted-foreground">
                        {template?.name ?? `#${c.template_id}`}
                      </TableCell>
                      <TableCell className="text-muted-foreground">
                        {list?.name ?? `#${c.contact_list_id}`}
                      </TableCell>
                      <TableCell>
                        {followTemplate ? (
                          <Badge variant="outline">
                            {followTemplate.name} · {c.follow_up_days}d
                            {c.auto_follow_up ? " · auto" : ""}
                          </Badge>
                        ) : (
                          <span className="text-xs text-muted-foreground">
                            None
                          </span>
                        )}
                      </TableCell>
                      <TableCell className="text-muted-foreground">
                        {c.created_at
                          ? new Date(c.created_at).toLocaleDateString()
                          : "—"}
                      </TableCell>
                      <TableCell className="text-right">
                        <div className="flex items-center justify-end gap-1">
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => setPreviewCampaign(c)}
                          >
                            <Eye />
                            Preview
                          </Button>
                          <DropdownMenu>
                            <DropdownMenuTrigger asChild>
                              <Button variant="ghost" size="icon">
                                <MoreHorizontal className="h-4 w-4" />
                              </Button>
                            </DropdownMenuTrigger>
                            <DropdownMenuContent align="end">
                              <DropdownMenuItem
                                onSelect={(e) => {
                                  e.preventDefault();
                                  if (c.status === "PAUSED") doResume(c.id);
                                  else doSend(c.id);
                                }}
                              >
                                {c.status === "PAUSED" ? <Play /> : <Send />}
                                {c.status === "PAUSED" ? "Resume sending" : "Send campaign"}
                              </DropdownMenuItem>
                              {c.status === "RUNNING" ? (
                                <DropdownMenuItem
                                  onSelect={(e) => {
                                    e.preventDefault();
                                    doPause(c.id);
                                  }}
                                >
                                  <Pause />
                                  Pause sending
                                </DropdownMenuItem>
                              ) : null}
                              {canFollowUp(c) ? (
                                <DropdownMenuItem
                                  onSelect={(e) => {
                                    e.preventDefault();
                                    doFollowUps(c.id);
                                  }}
                                >
                                  <Repeat2 />
                                  Run follow-ups
                                </DropdownMenuItem>
                              ) : null}
                              <DropdownMenuItem
                                className="text-destructive focus:text-destructive"
                                onSelect={(e) => {
                                  e.preventDefault();
                                  setDeleteTarget(c);
                                }}
                                data-testid="delete-campaign-btn"
                              >
                                <Trash2 />
                                Delete
                              </DropdownMenuItem>
                            </DropdownMenuContent>
                          </DropdownMenu>
                        </div>
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </div>
        )}
      </section>

      <Dialog
        open={Boolean(previewCampaign)}
        onOpenChange={(o) => !o && setPreviewCampaign(null)}
      >
        <DialogContent className="flex max-h-[90vh] max-w-5xl grid-rows-none flex-col gap-0 overflow-hidden p-0">
          <DialogHeader className="border-b border-border px-6 py-4 pr-12">
            <div className="flex items-center gap-2">
              <DialogTitle>{previewCampaign?.name ?? "Campaign"}</DialogTitle>
              {current?.status ? <StatusBadge status={current.status} /> : null}
            </div>
            <DialogDescription>
              Live preview rendered against a sample contact.
            </DialogDescription>
          </DialogHeader>
          <div className="min-h-0 flex-1 overflow-y-auto">
            {previewError ? (
              <Alert variant="destructive" className="m-6">
                <AlertDescription>{previewError}</AlertDescription>
              </Alert>
            ) : null}

            {previewLoading ? (
              <div className="space-y-3 p-6">
                <Skeleton className="h-20 w-full" />
                <Skeleton className="h-48 w-full" />
              </div>
            ) : preview ? (
              <div className="grid min-h-[520px] lg:grid-cols-[18rem_minmax(0,1fr)]">
                <aside className="space-y-4 border-b border-border bg-muted/20 p-6 lg:border-b-0 lg:border-r">
                  <Card>
                    <CardHeader>
                      <CardTitle className="text-sm">Subject</CardTitle>
                    </CardHeader>
                    <CardContent className="break-words text-sm">
                      {preview.subject_rendered}
                    </CardContent>
                  </Card>

                  <Card>
                    <CardHeader>
                      <CardTitle className="text-sm">Sample recipient</CardTitle>
                    </CardHeader>
                    <CardContent className="space-y-1 text-sm text-muted-foreground">
                      <p className="break-words font-medium text-foreground">
                        {preview.sample_contact?.name}
                      </p>
                      <p
                        className="truncate"
                        title={preview.sample_contact?.email}
                      >
                        {preview.sample_contact?.email}
                      </p>
                      <p className="break-words">
                        {preview.sample_contact?.company}
                      </p>
                    </CardContent>
                  </Card>

                  {current?.follow_up_template_id ? (
                    <Card>
                      <CardHeader>
                        <CardTitle className="text-sm">Follow-ups</CardTitle>
                      </CardHeader>
                      <CardContent>
                        <AutoFollowUpToggle
                          days={current.follow_up_days}
                          checked={Boolean(current.auto_follow_up)}
                          disabled={savingAuto}
                          onChange={(enabled) =>
                            doAutoFollowUp({ id: current.id, enabled })
                          }
                        />
                      </CardContent>
                    </Card>
                  ) : null}

                  {metrics ? (
                    <Card>
                      <CardHeader>
                        <CardTitle className="text-sm">Metrics</CardTitle>
                      </CardHeader>
                      <CardContent className="space-y-3 text-sm">
                        <Metric label="Sent" value={metrics.sent_main_count} />
                        <Metric label="Opened" value={metrics.opened_main_count} />
                        <Metric
                          label="Open rate"
                          value={`${(metrics.open_rate_pct ?? 0).toFixed(1)}%`}
                        />
                      </CardContent>
                    </Card>
                  ) : null}

                  <Card>
                    <CardHeader>
                      <CardTitle className="text-sm">Unopened contacts</CardTitle>
                      <CardDescription>
                        {unopened.length} waiting for an open.
                      </CardDescription>
                    </CardHeader>
                    <CardContent>
                      {unopened.length === 0 ? (
                        <p className="text-sm text-muted-foreground">None</p>
                      ) : (
                        <div className="max-h-40 space-y-2 overflow-y-auto text-sm">
                          {unopened.map((u) => (
                            <div key={u.email_id}>
                              <p className="font-medium text-foreground">
                                {u.recruiter_name}
                              </p>
                              <p className="truncate text-xs text-muted-foreground">
                                {u.recruiter_email}
                              </p>
                            </div>
                          ))}
                        </div>
                      )}
                    </CardContent>
                  </Card>
                </aside>

                <section className="bg-muted/10 p-6">
                  <div className="mx-auto min-h-[520px] max-w-2xl rounded-lg border border-border bg-white p-6 text-zinc-900 shadow-sm">
                    <div
                      dangerouslySetInnerHTML={{
                        __html: sanitizeHtml(preview.body_html_rendered),
                      }}
                    />
                  </div>
                </section>
              </div>
            ) : (
              <p className="p-6 text-sm text-muted-foreground">No preview yet.</p>
            )}
          </div>
          <DialogFooter className="sticky bottom-0 border-t border-border bg-card/95 px-6 py-4 backdrop-blur sm:items-center sm:justify-between">
            <CampaignSendProgress progress={progress} />
            <div className="flex flex-col-reverse gap-2 sm:flex-row">
              <Button
                variant="outline"
                onClick={() => setPreviewCampaign(null)}
              >
                Close
              </Button>
              {current && canFollowUp(current) ? (
                <Button
                  variant="outline"
                  onClick={() => doFollowUps(current.id)}
                  loading={followingUp}
                >
                  <Repeat2 />
                  Run follow-ups
                </Button>
              ) : null}
              {pausable ? (
                <Button
                  variant="outline"
                  onClick={() => doPause(current.id)}
                  loading={pausing}
                >
                  <Pause />
                  Pause
                </Button>
              ) : null}
              {paused ? (
                <Button onClick={() => doResume(current.id)} loading={resuming}>
                  <Play />
                  Resume
                </Button>
              ) : (
                <Button onClick={() => doSend(current.id)} loading={sending}>
                  <Send />
                  Send campaign
                </Button>
              )}
            </div>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog
        open={Boolean(deleteTarget)}
        onOpenChange={(o) => !o && !deleting && setDeleteTarget(null)}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete campaign?</DialogTitle>
            <DialogDescription>
              "<strong>{deleteTarget?.name}</strong>" will be removed. The
              template and contact list will not be touched.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              variant="outline"
              onClick={() => setDeleteTarget(null)}
              disabled={deleting}
            >
              Cancel
            </Button>
            <Button
              variant="destructive"
              onClick={() => doDelete()}
              loading={deleting}
              data-testid="confirm-delete-campaign-btn"
            >
              Delete campaign
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function Metric({ label, value }) {
  return (
    <div className="flex items-center justify-between gap-3">
      <span className="text-xs uppercase tracking-wide text-muted-foreground">
        {label}
      </span>
      <span className="font-semibold text-foreground">{value}</span>
    </div>
  );
}

function StatusBadge({ status }) {
  const known = STATUS[status];
  if (!known) return null;
  return <Badge variant={known.variant}>{known.label}</Badge>;
}

function AutoFollowUpToggle({ days, checked, disabled, onChange }) {
  return (
    <label className="flex items-start gap-2 text-sm">
      <input
        type="checkbox"
        className="mt-1 h-4 w-4 accent-primary"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
      />
      <span>
        <span className="font-medium">Send follow-ups automatically</span>
        <span className="block text-xs text-muted-foreground">
          About once an hour, anyone who has not opened your email after{" "}
          {days} days gets the follow-up once, including people emailed earlier.
          Paused campaigns send nothing.
        </span>
      </span>
    </label>
  );
}

function CampaignSendProgress({ progress }) {
  const total = progress?.total ?? 0;
  const waiting = progress?.follow_ups_pending ?? 0;
  if (!progress || (total === 0 && waiting === 0)) {
    return <div className="min-h-[2.25rem] flex-1" />;
  }

  const finished = progress.sent + progress.failed;
  const value = total > 0 ? Math.round((finished / total) * 100) : 0;
  const label = [
    `Sent ${progress.sent} of ${total}`,
    progress.failed ? `${progress.failed} failed` : null,
    waiting ? `${plural(waiting, "follow-up")} waiting` : null,
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <div className="min-w-0 flex-1 space-y-1.5 text-left" role="status">
      <div className="flex items-center justify-between gap-3 text-xs text-muted-foreground">
        <span>{label}</span>
        <span>{value}%</span>
      </div>
      <Progress value={value} />
      {progress.reason ? (
        <p className="text-xs text-warning">{progress.reason}</p>
      ) : null}
    </div>
  );
}

function FormField({ label, children }) {
  const id = React.useId();
  return (
    <div className="space-y-2">
      <Label htmlFor={id}>{label}</Label>
      <div id={id}>{children}</div>
    </div>
  );
}
