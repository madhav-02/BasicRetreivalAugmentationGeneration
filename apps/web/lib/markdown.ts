/**
 * Shows an answer's Markdown as formatted text, and nothing more.
 *
 * An answer can repeat anything a document says, so it is not trusted. HTML in it is shown
 * as plain text. Images aren't loaded, because fetching one tells its server that you are
 * reading this, and its address could carry text from your documents. Links aren't
 * clickable, for the same reason, but their address is shown.
 */

import { createElement as h, type ReactNode } from "react";
import Markdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

type Children = { children?: ReactNode };

const styled =
  (tag: string, className: string) =>
  ({ children }: Children) =>
    h(tag, { className }, children);

// Answers sit under the question's own heading, so theirs all get the same lower level.
const heading = styled("h3", "font-semibold");

const components: Components = {
  a: ({ href, children }) =>
    h("span", null, children, href && href !== children ? ` (${href})` : null),
  img: ({ alt }) => h("span", null, alt ? `[image: ${alt}]` : "[image]"),
  h1: heading,
  h2: heading,
  h3: heading,
  h4: heading,
  h5: heading,
  h6: heading,
  ul: styled("ul", "flex list-disc flex-col gap-1 pl-5"),
  ol: ({ start, children }) =>
    h("ol", { start, className: "flex list-decimal flex-col gap-1 pl-5" }, children),
  blockquote: styled(
    "blockquote",
    "border-l-2 border-neutral-300 pl-3 dark:border-neutral-700",
  ),
  code: styled("code", "rounded bg-neutral-100 px-1 text-sm dark:bg-neutral-900"),
  pre: styled(
    "pre",
    "overflow-x-auto rounded-md bg-neutral-100 p-3 dark:bg-neutral-900",
  ),
  // Wide tables scroll sideways on their own instead of stretching the page.
  table: ({ children }) =>
    h(
      "div",
      { className: "overflow-x-auto" },
      h("table", { className: "text-left text-sm" }, children),
    ),
  th: styled("th", "border-b border-neutral-400 px-2 py-1 font-semibold"),
  td: styled(
    "td",
    "border-b border-neutral-200 px-2 py-1 align-top dark:border-neutral-800",
  ),
};

export function AnswerText({ text }: { text: string }) {
  return h(
    "div",
    { className: "flex flex-col gap-3 leading-relaxed wrap-anywhere" },
    h(Markdown, { remarkPlugins: [remarkGfm], components, children: text }),
  );
}
