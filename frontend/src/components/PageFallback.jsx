import React from "react";

import { Skeleton } from "@/components/ui/skeleton";

/** Stands in for a page while its code loads. */
export default function PageFallback() {
  return (
    <div className="space-y-4 p-4" role="status" aria-label="Loading">
      <Skeleton className="h-8 w-56" />
      <Skeleton className="h-4 w-80" />
      <Skeleton className="h-48 w-full" />
    </div>
  );
}
