import React from "react";
import {
  Eye,
  MoreHorizontal,
  Pause,
  Play,
  Repeat2,
  Send,
  Trash2,
} from "lucide-react";

import { canFollowUp } from "@/components/campaigns/campaignStatus";
import StatusBadge from "@/components/campaigns/StatusBadge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";

export default function CampaignTable({
  campaigns,
  templates,
  contactLists,
  loading,
  onPreview,
  onSend,
  onResume,
  onPause,
  onFollowUps,
  onDelete,
}) {
  return (
    <section>
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-base font-semibold">Your campaigns</h2>
      </div>
      {loading ? (
        <Skeleton className="h-48 w-full rounded-lg" />
      ) : campaigns.length === 0 ? (
        <Card>
          <CardContent className="py-10 text-center text-sm text-muted-foreground">
            No campaigns yet. Create your first above.
          </CardContent>
        </Card>
      ) : (
        <div className="overflow-hidden rounded-lg border border-border bg-card">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Name</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Template</TableHead>
                <TableHead>Contact list</TableHead>
                <TableHead>Follow-up</TableHead>
                <TableHead>Created</TableHead>
                <TableHead className="w-12 text-right">Actions</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {campaigns.map((c) => {
                const template = templates.find((t) => t.id === c.template_id);
                const list = contactLists.find(
                  (l) => l.id === c.contact_list_id
                );
                const followTemplate = templates.find(
                  (t) => t.id === c.follow_up_template_id
                );
                return (
                  <TableRow key={c.id}>
                    <TableCell className="font-medium text-foreground">
                      {c.name}
                    </TableCell>
                    <TableCell>
                      <StatusBadge status={c.status} />
                    </TableCell>
                    <TableCell className="text-muted-foreground">
                      {template?.name ?? `#${c.template_id}`}
                    </TableCell>
                    <TableCell className="text-muted-foreground">
                      {list?.name ?? `#${c.contact_list_id}`}
                    </TableCell>
                    <TableCell>
                      {followTemplate ? (
                        <Badge variant="outline">
                          {followTemplate.name} · {c.follow_up_days}d
                          {c.auto_follow_up ? " · auto" : ""}
                        </Badge>
                      ) : (
                        <span className="text-xs text-muted-foreground">
                          None
                        </span>
                      )}
                    </TableCell>
                    <TableCell className="text-muted-foreground">
                      {c.created_at
                        ? new Date(c.created_at).toLocaleDateString()
                        : "—"}
                    </TableCell>
                    <TableCell className="text-right">
                      <div className="flex items-center justify-end gap-1">
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => onPreview(c)}
                        >
                          <Eye />
                          Preview
                        </Button>
                        <DropdownMenu>
                          <DropdownMenuTrigger asChild>
                            <Button variant="ghost" size="icon">
                              <MoreHorizontal className="h-4 w-4" />
                            </Button>
                          </DropdownMenuTrigger>
                          <DropdownMenuContent align="end">
                            <DropdownMenuItem
                              onSelect={(e) => {
                                e.preventDefault();
                                if (c.status === "PAUSED") onResume(c.id);
                                else onSend(c.id);
                              }}
                            >
                              {c.status === "PAUSED" ? <Play /> : <Send />}
                              {c.status === "PAUSED" ? "Resume sending" : "Send campaign"}
                            </DropdownMenuItem>
                            {c.status === "RUNNING" ? (
                              <DropdownMenuItem
                                onSelect={(e) => {
                                  e.preventDefault();
                                  onPause(c.id);
                                }}
                              >
                                <Pause />
                                Pause sending
                              </DropdownMenuItem>
                            ) : null}
                            {canFollowUp(c) ? (
                              <DropdownMenuItem
                                onSelect={(e) => {
                                  e.preventDefault();
                                  onFollowUps(c.id);
                                }}
                              >
                                <Repeat2 />
                                Run follow-ups
                              </DropdownMenuItem>
                            ) : null}
                            <DropdownMenuItem
                              className="text-destructive focus:text-destructive"
                              onSelect={(e) => {
                                e.preventDefault();
                                onDelete(c);
                              }}
                              data-testid="delete-campaign-btn"
                            >
                              <Trash2 />
                              Delete
                            </DropdownMenuItem>
                          </DropdownMenuContent>
                        </DropdownMenu>
                      </div>
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </div>
      )}
    </section>
  );
}
