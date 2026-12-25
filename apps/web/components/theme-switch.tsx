"use client";

import { useSyncExternalStore } from "react";
import { Icon } from "@/components/icons";
import { chooseTheme, currentTheme, onThemeChange } from "@/lib/theme";

/** Switches between light and dark, and remembers it in this browser. */
export function ThemeSwitch() {
  const theme = useSyncExternalStore(onThemeChange, currentTheme, () => "light");
  const dark = theme === "dark";
  return (
    <button
      type="button"
      role="switch"
      aria-checked={dark}
      aria-label="Dark mode"
      title={dark ? "Switch to light mode" : "Switch to dark mode"}
      onClick={() => chooseTheme(dark ? "light" : "dark")}
      className="flex w-12 rounded-full border border-line bg-line p-0.5"
    >
      <span
        className={`rounded-full bg-background p-1 transition-transform motion-reduce:transition-none ${dark ? "translate-x-5" : ""}`}
      >
        <Icon name={dark ? "moon" : "sun"} size={14} />
      </span>
    </button>
  );
}
