import React from "react";

import { sanitizeHtml } from "@/lib/sanitizeHtml";
import { cn } from "@/lib/utils";

// Links keep a new window as their target, which the sandbox does not allow, so
// a click does not replace the preview.
const HEAD = `<!doctype html><meta charset="utf-8"><base target="_blank"><style>
body { margin: 24px; background: #fff; color: #18181b; overflow-wrap: break-word;
  font: 14px/1.5 Inter, ui-sans-serif, system-ui, sans-serif; }
img { max-width: 100%; height: auto; }
</style>`;

/**
 * Email HTML as written by a user. It is sanitised and then shown in a
 * sandboxed frame, so it cannot run scripts, touch the app or change its styles.
 */
export default function HtmlPreview({ html, className }) {
  return (
    <iframe
      title="Email preview"
      sandbox=""
      srcDoc={HEAD + sanitizeHtml(html)}
      className={cn("block w-full border-0 bg-white", className)}
    />
  );
}
