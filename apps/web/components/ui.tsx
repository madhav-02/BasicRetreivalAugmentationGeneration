/** Styles and small pieces shared between screens, so they look the same everywhere. */

import type { ReactNode } from "react";

/** For the main thing to do. */
export const primaryButton =
  "rounded-md bg-foreground px-3 py-1.5 text-sm font-medium text-background";

/** The same, for a button with only an icon. */
export const iconButton =
  "rounded-lg bg-foreground p-2 text-background disabled:opacity-40";

/** For everything else you can do. */
export const outlineButton =
  "rounded-md border border-line px-2 py-1 disabled:opacity-60";

/** For actions on one row of a list. */
export const smallButton =
  "rounded px-1.5 py-0.5 text-sm hover:bg-surface disabled:opacity-60";

export const dangerText = "text-danger";

export const mutedText = "text-muted";

/** Something that went wrong, also read out by screen readers. */
export function ErrorText({ children }: { children: ReactNode }) {
  return (
    <p role="alert" className={`text-sm ${dangerText}`}>
      {children}
    </p>
  );
}
