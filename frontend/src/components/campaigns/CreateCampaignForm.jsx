import React, { useState } from "react";
import { Plus } from "lucide-react";

import { createCampaign } from "@/lib/api";
import { useAction } from "@/lib/useAction";

import AutoFollowUpToggle from "@/components/campaigns/AutoFollowUpToggle";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

const NONE_TEMPLATE = "__none__";

export default function CreateCampaignForm({ templates, contactLists, onCreated }) {
  const [form, setForm] = useState({
    name: "",
    template_id: "",
    contact_list_id: "",
    follow_up_template_id: "",
    follow_up_days: 5,
    auto_follow_up: false,
  });

  const { run: doCreate, isPending: creating } = useAction(
    () => {
      const payload = {
        name: form.name,
        template_id: Number(form.template_id),
        contact_list_id: Number(form.contact_list_id),
        follow_up_template_id:
          form.follow_up_template_id && form.follow_up_template_id !== NONE_TEMPLATE
            ? Number(form.follow_up_template_id)
            : null,
        follow_up_days: Number(form.follow_up_days),
      };
      payload.auto_follow_up =
        payload.follow_up_template_id !== null && form.auto_follow_up;
      return createCampaign(payload);
    },
    {
      loading: "Creating campaign...",
      success: (c) => `Campaign "${c.name}" created`,
      onSuccess: async () => {
        await onCreated();
        setForm((f) => ({ ...f, name: "", auto_follow_up: false }));
      },
    }
  );

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-lg">Create campaign</CardTitle>
        <CardDescription>
          We'll combine the template, list, and (optional) follow-up into a
          single campaign you can send.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <div className="grid gap-4 md:grid-cols-2">
          <FormField label="Name">
            <Input
              value={form.name}
              onChange={(e) =>
                setForm((f) => ({ ...f, name: e.target.value }))
              }
              placeholder="e.g. Spring SWE outreach"
            />
          </FormField>
          <FormField label="Template">
            <Select
              value={form.template_id ? String(form.template_id) : ""}
              onValueChange={(v) =>
                setForm((f) => ({ ...f, template_id: v }))
              }
            >
              <SelectTrigger>
                <SelectValue placeholder="Pick a template" />
              </SelectTrigger>
              <SelectContent>
                {templates.map((t) => (
                  <SelectItem key={t.id} value={String(t.id)}>
                    {t.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </FormField>
          <FormField label="Contact list">
            <Select
              value={form.contact_list_id ? String(form.contact_list_id) : ""}
              onValueChange={(v) =>
                setForm((f) => ({ ...f, contact_list_id: v }))
              }
            >
              <SelectTrigger>
                <SelectValue placeholder="Pick a list" />
              </SelectTrigger>
              <SelectContent>
                {contactLists.map((l) => (
                  <SelectItem key={l.id} value={String(l.id)}>
                    {l.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </FormField>
          <FormField label="Follow-up template (optional)">
            <Select
              value={
                form.follow_up_template_id
                  ? String(form.follow_up_template_id)
                  : NONE_TEMPLATE
              }
              onValueChange={(v) =>
                setForm((f) => ({
                  ...f,
                  follow_up_template_id: v === NONE_TEMPLATE ? "" : v,
                }))
              }
            >
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={NONE_TEMPLATE}>None</SelectItem>
                {templates.map((t) => (
                  <SelectItem key={t.id} value={String(t.id)}>
                    {t.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </FormField>
          <FormField label="Follow-up after (days)">
            <Input
              type="number"
              min={1}
              max={30}
              value={form.follow_up_days}
              onChange={(e) =>
                setForm((f) => ({ ...f, follow_up_days: e.target.value }))
              }
            />
          </FormField>
          {form.follow_up_template_id ? (
            <div className="md:col-span-2">
              <AutoFollowUpToggle
                days={form.follow_up_days}
                checked={form.auto_follow_up}
                onChange={(enabled) =>
                  setForm((f) => ({ ...f, auto_follow_up: enabled }))
                }
              />
            </div>
          ) : null}
          <div className="flex items-end">
            <Button
              onClick={() => doCreate()}
              loading={creating}
              disabled={
                creating ||
                !form.name.trim() ||
                !form.template_id ||
                !form.contact_list_id
              }
            >
              <Plus />
              Create campaign
            </Button>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

function FormField({ label, children }) {
  const id = React.useId();
  return (
    <div className="space-y-2">
      <Label htmlFor={id}>{label}</Label>
      <div id={id}>{children}</div>
    </div>
  );
}
