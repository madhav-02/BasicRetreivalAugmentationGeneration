/** Styles and small pieces shared between screens, so they look the same everywhere. */

import type { ReactNode } from "react";

/** For the main thing to do. */
export const primaryButton =
  "rounded-md bg-foreground px-3 py-1.5 text-sm font-medium text-background";

/** For everything else you can do. */
export const outlineButton =
  "rounded-md border border-neutral-300 px-2 py-1 disabled:opacity-60 dark:border-neutral-700";

/** For actions on one row of a list. */
export const smallButton =
  "rounded px-1.5 py-0.5 text-sm hover:bg-neutral-200 disabled:opacity-60 dark:hover:bg-neutral-800";

export const dangerText = "text-red-700 dark:text-red-400";

export const mutedText = "text-neutral-600 dark:text-neutral-400";

/** Something that went wrong, also read out by screen readers. */
export function ErrorText({ children }: { children: ReactNode }) {
  return (
    <p role="alert" className={`text-sm ${dangerText}`}>
      {children}
    </p>
  );
}
