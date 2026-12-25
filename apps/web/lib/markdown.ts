/**
 * Shows an answer's Markdown as formatted text, and nothing more.
 *
 * An answer can repeat anything a document says, so it is not trusted. HTML in it is shown
 * as plain text. Images aren't loaded, because fetching one tells its server that you are
 * reading this, and its address could carry text from your documents. Links aren't
 * clickable, for the same reason, but their address is shown.
 */

import { createElement as h, type ReactNode, useMemo } from "react";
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
    "border-l-2 border-line pl-3",
  ),
  code: styled("code", "rounded bg-surface px-1 text-sm"),
  pre: styled(
    "pre",
    "overflow-x-auto rounded-md bg-surface p-3",
  ),
  // Wide tables scroll sideways on their own instead of stretching the page.
  table: ({ children }) =>
    h(
      "div",
      { className: "overflow-x-auto" },
      h("table", { className: "text-left text-sm" }, children),
    ),
  th: styled("th", "border-b border-line px-2 py-1 font-semibold"),
  td: styled(
    "td",
    "border-b border-line px-2 py-1 align-top",
  ),
};

type Node = {
  type: string;
  tagName?: string;
  value?: string;
  properties?: Record<string, string>;
  children?: Node[];
};

const MARKER = /\[(\d+)\]/;

/** Turns the text "[2]" into an element, outside code. No other text can make a <sup>. */
function markCitations() {
  return function walk(node: Node) {
    if (node.tagName === "code") return;
    node.children = node.children?.flatMap((child) => {
      if (child.type !== "text") {
        walk(child);
        return [child];
      }
      // Splitting on a pattern with a group gives: text, number, text, number, text…
      return (child.value ?? "").split(MARKER).map((part, i): Node =>
        i % 2 === 0
          ? { type: "text", value: part }
          : {
              type: "element",
              tagName: "sup",
              properties: {},
              children: [{ type: "text", value: part }],
            },
      );
    });
  };
}

/**
 * `citation` draws the marker of a source, such as [2]. Must stay the same function between
 * renders. Without it, markers stay plain text.
 */
export function AnswerText({
  text,
  citation,
}: {
  text: string;
  citation?: (number: number) => ReactNode;
}) {
  const drawn = useMemo(
    (): Components =>
      citation === undefined
        ? components
        : { ...components, sup: ({ children }) => citation(Number(children)) },
    [citation],
  );
  return h(
    "div",
    { className: "flex flex-col gap-3 leading-relaxed wrap-anywhere" },
    h(Markdown, {
      remarkPlugins: [remarkGfm],
      rehypePlugins: citation === undefined ? [] : [markCitations],
      components: drawn,
      children: text,
    }),
  );
}
