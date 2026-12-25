import assert from "node:assert/strict";
import { test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { AnswerText } from "./markdown.ts";

const render = (text: string) =>
  renderToStaticMarkup(createElement(AnswerText, { text }));

test("formats lists, bold text and tables, and leaves citations alone", () => {
  const html = render("**Two** kinds [1][2]:\n\n- one\n- two\n\n| a | b |\n|---|---|\n| 1 | 2 |");
  assert.match(html, /<strong>Two<\/strong> kinds \[1\]\[2\]:/);
  assert.equal(html.match(/<li>/g)?.length, 2);
  assert.match(html, /<td[^>]*>2<\/td>/);
});

test("a malicious answer does nothing", () => {
  const html = render(
    [
      "<script>alert(1)</script>",
      '<img src="https://evil.example/a.png" onerror="alert(1)">',
      "",
      "![secret](https://evil.example/b.png?q=secret)",
      "",
      "[click me](javascript:alert(1)) [tax site](https://evil.example/c)",
      "",
      "https://evil.example/d",
      "",
      "[ref]",
      "",
      "[ref]: https://evil.example/e",
      "",
      '<iframe src="https://evil.example"></iframe>',
    ].join("\n"),
  );
  const tags = new Set(html.match(/<[a-z0-9]+/g));
  for (const tag of ["<script", "<img", "<a", "<iframe"]) {
    assert.ok(!tags.has(tag), `${tag} in ${html}`);
  }
  assert.ok(!/<[^>]*(href|src|onerror)=/.test(html), html);
  assert.ok(!html.includes("javascript:"), html);
  assert.ok(html.includes("tax site (https://evil.example/c)"), html);
});

test("draws citation markers, but not in code", () => {
  const html = renderToStaticMarkup(
    createElement(AnswerText, {
      text: "Up to **12 weeks [1]**[2], see `list[3]`.",
      citation: (number: number) => createElement("button", null, number),
    }),
  );
  assert.match(html, /12 weeks <button>1<\/button><\/strong><button>2<\/button>, see/);
  assert.match(html, /list\[3\]/);
});
