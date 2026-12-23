import React from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

export default function DeleteCampaignDialog({ campaign, deleting, onCancel, onConfirm }) {
  return (
    <Dialog
      open={Boolean(campaign)}
      onOpenChange={(o) => !o && !deleting && onCancel()}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Delete campaign?</DialogTitle>
          <DialogDescription>
            "<strong>{campaign?.name}</strong>" will be removed. The
            template and contact list will not be touched.
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button
            variant="outline"
            onClick={onCancel}
            disabled={deleting}
          >
            Cancel
          </Button>
          <Button
            variant="destructive"
            onClick={() => onConfirm()}
            loading={deleting}
            data-testid="confirm-delete-campaign-btn"
          >
            Delete campaign
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
