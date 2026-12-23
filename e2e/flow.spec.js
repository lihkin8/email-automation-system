// Import contacts, write a template, send a campaign, see an open.
import { expect, test as base } from "@playwright/test";

import { startStack } from "./stack.js";

const test = base.extend({
  stack: async ({}, use, testInfo) => {
    const stack = await startStack();
    await use(stack);
    if (testInfo.status !== testInfo.expectedStatus) {
      await testInfo.attach("stack.log", { body: stack.logs(), contentType: "text/plain" });
      console.log(stack.logs().split("\n").slice(-60).join("\n"));
    }
    await stack.stop();
  },
});

/** The headers and decoded HTML of a message as the app gave it to Gmail. */
function parse(message) {
  const header = (text, name) => text.match(new RegExp(`^${name}: (.*)$`, "im"))?.[1].trim();
  const headers = message.split(/\r?\n\r?\n/, 1)[0];
  const boundary = headers.match(/boundary="([^"]+)"/)[1];
  const part = message.split(`--${boundary}`).find((p) => /Content-Type: text\/html/i.test(p));
  const [partHeaders, ...rest] = part.trim().split(/\r?\n\r?\n/);
  let body = rest.join("\n\n");
  if (/base64/i.test(header(partHeaders, "Content-Transfer-Encoding"))) {
    body = Buffer.from(body, "base64").toString();
  }
  return { to: header(headers, "to"), subject: header(headers, "subject"), body };
}

test("a campaign reaches every contact once and an open shows up", async ({ page, stack }) => {
  // Chromium reports Content-Security-Policy violations as console errors.
  const problems = [];
  // Playwright's own trace recorder tries to run a script in the sandboxed email
  // preview, which Chromium reports. It does not happen with tracing off.
  const fromRecorder = /^Blocked script execution in 'about:srcdoc'/;
  page.on("console", (message) => {
    if (message.type() === "error" && !fromRecorder.test(message.text())) {
      problems.push(message.text());
    }
  });
  page.on("pageerror", (error) => problems.push(error.message));
  await page
    .context()
    .addCookies([{ name: "session_token", value: stack.user.session, url: stack.appUrl }]);

  const contacts = [
    { first: "Ada", last: "Lovelace", company: "Acme" },
    { first: "Grace", last: "Hopper", company: "Acme" },
    { first: "Alan", last: "Turing", company: "Globex" },
  ].map((c) => ({ ...c, email: `${c.first.toLowerCase()}.${stack.runId}@example.com` }));
  const file = ["Acme", "Globex"]
    .flatMap((company) => [
      `${company}:`,
      ...contacts
        .filter((c) => c.company === company)
        .map((c) => `${c.email} - ${c.first} ${c.last}`),
    ])
    .join("\n");

  await test.step("import contacts from a text file", async () => {
    await page.goto(`${stack.appUrl}/contacts/import`);
    await page.getByTestId("file-input").setInputFiles({
      name: "contacts.txt",
      mimeType: "text/plain",
      buffer: Buffer.from(file),
    });
    await page.getByRole("textbox", { name: "List name" }).fill("Pioneers");
    await page.getByRole("button", { name: "Confirm Import" }).click();
    await expect(page.getByText("Successfully imported 3 contacts")).toBeVisible();
  });

  await test.step("create a template with variables", async () => {
    await page.goto(`${stack.appUrl}/templates`);
    await page.getByTestId("create-new-btn").click();
    await page.getByTestId("choose-freeform").click();
    await page.getByTestId("rte-name").fill("Introduction");
    await page.getByTestId("rte-subject").fill("Hello {{first_name}}");
    await page.getByTestId("editor-content").locator("[contenteditable]").click();
    await page.keyboard.type("I would like to work at ");
    await page.getByTestId("var-chip-{{company}}").click();
    await page.getByRole("button", { name: "Save Template" }).click();
    await expect(page.getByRole("cell", { name: "Introduction" })).toBeVisible();
  });

  await test.step("create a campaign", async () => {
    await page.goto(`${stack.appUrl}/campaigns`);
    await page.getByPlaceholder("e.g. Spring SWE outreach").fill("Outreach");
    await page.getByRole("combobox").filter({ hasText: "Pick a template" }).click();
    await page.getByRole("option", { name: "Introduction" }).click();
    await page.getByRole("combobox").filter({ hasText: "Pick a list" }).click();
    await page.getByRole("option", { name: "Pioneers" }).click();
    await page.getByRole("button", { name: "Create campaign" }).click();
    await page.getByRole("button", { name: "Preview" }).click();
  });

  const dialog = page.getByRole("dialog");
  const send = dialog.getByRole("button", { name: "Send campaign" });

  await test.step("send it and wait for it to finish", async () => {
    await send.click();
    await expect(dialog.getByText("Sent 3 of 3")).toBeVisible({ timeout: 30_000 });
  });

  await test.step("sending again emails nobody twice", async () => {
    await send.click();
    // Nothing was queued, so nothing can be sent later either.
    await expect(page.getByText("Nothing new to send · 3 already emailed")).toBeVisible();
    await expect(dialog.getByText("Sent 3 of 3")).toBeVisible();
  });

  const sent = stack.gmail.messages.map(parse);
  expect(sent.map((m) => m.to).sort()).toEqual(contacts.map((c) => c.email).sort());
  const pixels = new Map();
  for (const contact of contacts) {
    const message = sent.find((m) => m.to === contact.email);
    expect(message.subject).toBe(`Hello ${contact.first}`);
    expect(message.body).toContain(`<p>I would like to work at ${contact.company}</p>`);
    const sources = [...message.body.matchAll(/<img src="([^"]+)"/g)].map((match) => match[1]);
    expect(sources).toHaveLength(1);
    expect(sources[0].startsWith(`${stack.workerUrl}/track/${stack.user.id}/`)).toBe(true);
    pixels.set(contact.first, sources[0]);
  }
  expect(new Set(pixels.values()).size).toBe(contacts.length);

  await test.step("an open reaches the dashboard through the Worker", async () => {
    const response = await fetch(pixels.get("Ada"), { headers: { "User-Agent": "e2e-mail-client" } });
    expect(response.status).toBe(200);
    expect(response.headers.get("content-type")).toBe("image/gif");

    await dialog.getByRole("button", { name: "Close" }).first().click();
    // The Worker delivers after it has answered, so look until it is there.
    const recent = page
      .getByRole("table")
      .filter({ has: page.getByRole("columnheader", { name: "Last opened" }) });
    await expect(async () => {
      await page.goto(stack.appUrl);
      await expect(recent.getByRole("row", { name: /Ada Lovelace/ })).toBeVisible({ timeout: 2000 });
    }).toPass({ timeout: 30_000 });
    await expect(recent.getByRole("row", { name: /Grace Hopper|Alan Turing/ })).toHaveCount(0);
  });

  expect(problems).toEqual([]);
});
