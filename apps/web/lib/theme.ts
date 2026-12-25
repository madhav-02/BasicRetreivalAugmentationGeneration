/** Light or dark: as the device is set, until you choose one yourself. */

export type Theme = "light" | "dark";

const KEY = "theme";
const DEVICE_IS_DARK = "(prefers-color-scheme: dark)";

/** Runs before the page is drawn, so it doesn't flash in the other theme first. */
export const APPLY_SAVED_THEME = `try{var t=localStorage.getItem("${KEY}");if(t==="light"||t==="dark")document.documentElement.dataset.theme=t}catch(e){}`;

const listeners = new Set<() => void>();

/** The theme being shown. */
export function currentTheme(): Theme {
  const chosen = document.documentElement.dataset.theme;
  if (chosen === "light" || chosen === "dark") return chosen;
  return window.matchMedia(DEVICE_IS_DARK).matches ? "dark" : "light";
}

export function chooseTheme(theme: Theme): void {
  document.documentElement.dataset.theme = theme;
  try {
    localStorage.setItem(KEY, theme);
  } catch {
    // Storage can be turned off. The choice then lasts until the page is reloaded.
  }
  for (const listener of listeners) listener();
}

/** Calls `listener` when the theme changes, here or on the device. */
export function onThemeChange(listener: () => void): () => void {
  const device = window.matchMedia(DEVICE_IS_DARK);
  listeners.add(listener);
  device.addEventListener("change", listener);
  return () => {
    listeners.delete(listener);
    device.removeEventListener("change", listener);
  };
}
