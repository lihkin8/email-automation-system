import React, { useEffect, useState } from "react";

import {
  deleteCampaign,
  listCampaigns,
  listContactLists,
  listTemplates,
} from "@/lib/api";
import { fireConfetti, useAction } from "@/lib/useAction";
import { useSendProgress } from "@/lib/useSendProgress";

import CampaignPreviewDialog from "@/components/campaigns/CampaignPreviewDialog";
import CampaignTable from "@/components/campaigns/CampaignTable";
import CreateCampaignForm from "@/components/campaigns/CreateCampaignForm";
import DeleteCampaignDialog from "@/components/campaigns/DeleteCampaignDialog";
import { useCampaignPreview } from "@/components/campaigns/useCampaignPreview";
import { useQueueActions } from "@/components/campaigns/useQueueActions";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";

const TABLE_REFRESH_MS = 5000;

export default function CampaignsPage() {
  const [campaigns, setCampaigns] = useState([]);
  const [templates, setTemplates] = useState([]);
  const [contactLists, setContactLists] = useState([]);
  const [loading, setLoading] = useState(true);
  const [fetchError, setFetchError] = useState(null);

  const [previewCampaign, setPreviewCampaign] = useState(null);
  const [deleteTarget, setDeleteTarget] = useState(null);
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

  const previewData = useCampaignPreview(previewCampaign);

  const anySending = campaigns.some((c) => c.status === "RUNNING");
  useEffect(() => {
    if (!anySending) return undefined;
    const timer = setInterval(() => {
      listCampaigns().then(setCampaigns, () => {});
    }, TABLE_REFRESH_MS);
    return () => clearInterval(timer);
  }, [anySending]);

  const progress = useSendProgress(
    previewCampaign?.id,
    refreshKey,
    async (finished) => {
      if (finished.status === "COMPLETED" && finished.sent > 0) fireConfetti();
      await refreshCampaigns().catch(() => {});
      await previewData.refreshResults(finished.campaign_id);
    }
  );

  const afterQueueChange = async () => {
    setRefreshKey((key) => key + 1);
    await refreshCampaigns().catch(() => {});
  };

  const actions = useQueueActions({ afterQueueChange, refreshCampaigns });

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

      <CreateCampaignForm
        templates={templates}
        contactLists={contactLists}
        onCreated={refreshCampaigns}
      />

      <CampaignTable
        campaigns={campaigns}
        templates={templates}
        contactLists={contactLists}
        loading={loading}
        onPreview={setPreviewCampaign}
        onSend={actions.onSend}
        onResume={actions.onResume}
        onPause={actions.onPause}
        onFollowUps={actions.onFollowUps}
        onDelete={setDeleteTarget}
      />

      <CampaignPreviewDialog
        campaign={previewCampaign}
        current={current}
        data={previewData}
        progress={progress}
        actions={actions}
        onClose={() => setPreviewCampaign(null)}
      />

      <DeleteCampaignDialog
        campaign={deleteTarget}
        deleting={deleting}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={doDelete}
      />
    </div>
  );
}
