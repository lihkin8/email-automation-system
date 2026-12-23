import React from "react";
import { describe, expect, test } from "vitest";
import { render, screen } from "@testing-library/react";

import HtmlPreview from "./HtmlPreview";

describe("HtmlPreview", () => {
  test("shows the HTML in a frame that can run nothing and reach nothing", () => {
    render(<HtmlPreview html={'<p style="color:red">Hi</p><script>alert(1)</script>'} />);

    const frame = screen.getByTitle("Email preview");
    expect(frame.tagName).toBe("IFRAME");
    // Neither scripts nor the app's origin, cookies, forms or popups.
    expect(frame).toHaveAttribute("sandbox", "");
    expect(frame.getAttribute("srcdoc")).toContain('<p style="color:red">Hi</p>');
    expect(frame.getAttribute("srcdoc")).not.toContain("<script");
    expect(document.querySelector("p")).toBeNull();
  });
});
