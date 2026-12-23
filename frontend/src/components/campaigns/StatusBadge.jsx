import React from "react";

import { Badge } from "@/components/ui/badge";

const STATUS = {
  DRAFT: { label: "Draft", variant: "outline" },
  RUNNING: { label: "Sending", variant: "info" },
  PAUSED: { label: "Paused", variant: "warning" },
  COMPLETED: { label: "Completed", variant: "success" },
};

export default function StatusBadge({ status }) {
  const known = STATUS[status];
  if (!known) return null;
  return <Badge variant={known.variant}>{known.label}</Badge>;
}
