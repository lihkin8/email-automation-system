import { useEffect, useState } from "react";

import {
  getCampaignMetrics,
  getCampaignPreview,
  getCampaignUnopened,
} from "@/lib/api";

/** The preview, numbers and unopened contacts of the campaign that is open. */
export function useCampaignPreview(previewCampaign) {
  const [preview, setPreview] = useState(null);
  const [metrics, setMetrics] = useState(null);
  const [unopened, setUnopened] = useState([]);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState(null);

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

  return {
    preview,
    metrics,
    unopened,
    loading: previewLoading,
    error: previewError,
    refreshResults,
  };
}
