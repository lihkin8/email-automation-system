import React from "react";

import { plural } from "@/components/campaigns/campaignStatus";
import { Progress } from "@/components/ui/progress";

export default function CampaignSendProgress({ progress }) {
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
