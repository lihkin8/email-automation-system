import React from "react";
import { Pause, Play, Repeat2, Send } from "lucide-react";

import { sanitizeHtml } from "@/lib/sanitizeHtml";

import AutoFollowUpToggle from "@/components/campaigns/AutoFollowUpToggle";
import CampaignSendProgress from "@/components/campaigns/CampaignSendProgress";
import { canFollowUp } from "@/components/campaigns/campaignStatus";
import StatusBadge from "@/components/campaigns/StatusBadge";
import { Alert, AlertDescription } from "@/components/ui/alert";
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
import { Skeleton } from "@/components/ui/skeleton";

/**
 * @param {object|null} campaign  The campaign that was opened; the dialog is closed without one.
 * @param {object|null} current   The same campaign as the list has it now.
 * @param {object} data           From useCampaignPreview.
 * @param {object} actions        From useQueueActions.
 */
export default function CampaignPreviewDialog({
  campaign,
  current,
  data,
  progress,
  actions,
  onClose,
}) {
  const { preview, metrics, unopened, loading, error } = data;
  const {
    onSend,
    sending,
    onResume,
    resuming,
    onPause,
    pausing,
    onFollowUps,
    followingUp,
    onAutoFollowUp,
    savingAuto,
  } = actions;
  const paused = current?.status === "PAUSED";
  const pausable =
    current?.status === "RUNNING" ||
    (!paused && (progress?.follow_ups_pending ?? 0) > 0);

  return (
    <Dialog
      open={Boolean(campaign)}
      onOpenChange={(o) => !o && onClose()}
    >
      <DialogContent className="flex max-h-[90vh] max-w-5xl grid-rows-none flex-col gap-0 overflow-hidden p-0">
        <DialogHeader className="border-b border-border px-6 py-4 pr-12">
          <div className="flex items-center gap-2">
            <DialogTitle>{campaign?.name ?? "Campaign"}</DialogTitle>
            {current?.status ? <StatusBadge status={current.status} /> : null}
          </div>
          <DialogDescription>
            Live preview rendered against a sample contact.
          </DialogDescription>
        </DialogHeader>
        <div className="min-h-0 flex-1 overflow-y-auto">
          {error ? (
            <Alert variant="destructive" className="m-6">
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          ) : null}

          {loading ? (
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
                          onAutoFollowUp({ id: current.id, enabled })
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
              onClick={onClose}
            >
              Close
            </Button>
            {current && canFollowUp(current) ? (
              <Button
                variant="outline"
                onClick={() => onFollowUps(current.id)}
                loading={followingUp}
              >
                <Repeat2 />
                Run follow-ups
              </Button>
            ) : null}
            {pausable ? (
              <Button
                variant="outline"
                onClick={() => onPause(current.id)}
                loading={pausing}
              >
                <Pause />
                Pause
              </Button>
            ) : null}
            {paused ? (
              <Button onClick={() => onResume(current.id)} loading={resuming}>
                <Play />
                Resume
              </Button>
            ) : (
              <Button onClick={() => onSend(current.id)} loading={sending}>
                <Send />
                Send campaign
              </Button>
            )}
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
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
