import React from "react";

export default function AutoFollowUpToggle({ days, checked, disabled, onChange }) {
  return (
    <label className="flex items-start gap-2 text-sm">
      <input
        type="checkbox"
        className="mt-1 h-4 w-4 accent-primary"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
      />
      <span>
        <span className="font-medium">Send follow-ups automatically</span>
        <span className="block text-xs text-muted-foreground">
          About once an hour, anyone who has not opened your email after{" "}
          {days} days gets the follow-up once, including people emailed earlier.
          Paused campaigns send nothing.
        </span>
      </span>
    </label>
  );
}
