// Polls a campaign's send queue while there is work left. The state lives on the
// server, so this also picks up after a reload.
import { useEffect, useRef, useState } from "react";

import { getSendProgress } from "@/lib/api";

export const POLL_MS = 2000;

export function hasWorkLeft(progress) {
  if (!progress) return false;
  if (progress.sending > 0) return true; // Even paused, this one is finishing.
  if (progress.status === "PAUSED" || progress.status === "DRAFT") return false;
  return progress.pending + progress.follow_ups_pending > 0;
}

/**
 * @param {number|undefined} campaignId  Nothing is polled without one.
 * @param {number} refreshKey            Change it after queueing or resuming.
 * @param {(progress: object) => void} onFinished  Called when watched work ends.
 */
export function useSendProgress(campaignId, refreshKey, onFinished) {
  const [state, setState] = useState({ campaignId: null, progress: null });
  const onFinishedRef = useRef(onFinished);
  onFinishedRef.current = onFinished;

  useEffect(() => {
    if (!campaignId) return undefined;
    let cancelled = false;
    let timer;
    let wasWorking = false;

    async function poll() {
      let next;
      try {
        next = await getSendProgress(campaignId);
      } catch {
        if (!cancelled) timer = setTimeout(poll, POLL_MS);
        return;
      }
      if (cancelled) return;
      setState({ campaignId, progress: next });
      if (hasWorkLeft(next)) {
        wasWorking = true;
        timer = setTimeout(poll, POLL_MS);
      } else if (wasWorking) {
        onFinishedRef.current?.(next);
      }
    }

    poll();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [campaignId, refreshKey]);

  // Never show one campaign's numbers under another.
  return state.campaignId === campaignId ? state.progress : null;
}
