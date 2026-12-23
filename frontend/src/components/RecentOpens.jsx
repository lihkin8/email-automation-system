import React, { useCallback, useEffect, useRef, useState } from "react";

import { fetchRecentOpens } from "@/lib/api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";

const REFRESH_MS = 30_000;

/** The latest opens, refreshed while the tab is visible. */
export default function RecentOpens() {
  const [opens, setOpens] = useState(null); // null until the first answer
  const [failed, setFailed] = useState(false);
  const loading = useRef(false);
  const mounted = useRef(true);

  const load = useCallback(async () => {
    if (loading.current) return; // A slow request is not doubled up.
    loading.current = true;
    try {
      const data = await fetchRecentOpens();
      if (!mounted.current) return;
      setOpens(data.recent_opens);
      setFailed(false);
    } catch {
      // The list already on screen stays.
      if (mounted.current) setFailed(true);
    } finally {
      loading.current = false;
    }
  }, []);

  useEffect(() => {
    mounted.current = true;
    let timer = null;
    const stop = () => {
      clearInterval(timer);
      timer = null;
    };
    const followVisibility = () => {
      stop();
      if (document.visibilityState !== "visible") return;
      load();
      timer = setInterval(load, REFRESH_MS);
    };
    followVisibility();
    document.addEventListener("visibilitychange", followVisibility);
    return () => {
      mounted.current = false;
      stop();
      document.removeEventListener("visibilitychange", followVisibility);
    };
  }, [load]);

  return (
    <Card>
      <CardContent className="p-0">
        <Body opens={opens} failed={failed} onRetry={load} />
        <p className="border-t border-border px-4 py-3 text-xs text-muted-foreground">
          Opens are an estimate. Apple Mail can show opens that didn&apos;t happen,
          blocked images hide real ones, and viewing your own Sent copy can count.
        </p>
      </CardContent>
    </Card>
  );
}

function Body({ opens, failed, onRetry }) {
  if (opens === null) {
    if (!failed) {
      return (
        <div role="status" aria-label="Loading recent opens" className="p-4">
          <Skeleton className="h-24 w-full" />
        </div>
      );
    }
    return (
      <div className="flex items-center justify-between gap-3 p-4 text-sm">
        <span>Couldn&apos;t load recent opens.</span>
        <Button variant="outline" size="sm" onClick={onRetry}>
          Try again
        </Button>
      </div>
    );
  }

  return (
    <>
      {failed ? (
        <p className="px-4 pt-3 text-xs text-muted-foreground">
          Couldn&apos;t refresh. Trying again shortly.
        </p>
      ) : null}
      {opens.length === 0 ? (
        <p className="p-4 text-sm text-muted-foreground">No opens yet.</p>
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Contact</TableHead>
              <TableHead>Company</TableHead>
              <TableHead>Last opened</TableHead>
              <TableHead className="text-right">Opens</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {opens.map((open) => (
              <TableRow key={open.email_id}>
                <TableCell className="font-medium">
                  {open.contact_name}
                  {open.email_type === "FOLLOW_UP" ? (
                    <Badge variant="secondary" className="ml-2">
                      Follow-up
                    </Badge>
                  ) : null}
                </TableCell>
                <TableCell>{open.company}</TableCell>
                <TableCell>{new Date(open.last_opened_at).toLocaleString()}</TableCell>
                <TableCell className="text-right tabular-nums">{open.open_count}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </>
  );
}
