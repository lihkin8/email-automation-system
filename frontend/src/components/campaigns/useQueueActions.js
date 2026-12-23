import {
  runCampaignFollowUps,
  sendCampaign,
  updateCampaign,
} from "@/lib/api";
import { useAction } from "@/lib/useAction";

import { plural } from "@/components/campaigns/campaignStatus";

/** Send, resume, pause and follow up: what the table and the dialog both do. */
export function useQueueActions({ afterQueueChange, refreshCampaigns }) {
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

  return {
    onSend: doSend,
    sending,
    onResume: doResume,
    resuming,
    onPause: doPause,
    pausing,
    onFollowUps: doFollowUps,
    followingUp,
    onAutoFollowUp: doAutoFollowUp,
    savingAuto,
  };
}
