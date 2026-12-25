"use client";

import {
  type ReactNode,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import { Icon } from "@/components/icons";

export const panelButton = "rounded-md p-1.5 hover:bg-line disabled:opacity-40";

/** How long the panel takes to slide in or out. The same as `duration-250` below. */
const SLIDE_MS = 250;

/** What a side panel shows, if anything. `open` and `close` never change. */
export function useSidePanel<T>() {
  const [shown, setShown] = useState<T | null>(null);
  const [closing, setClosing] = useState(false);

  const open = useCallback((next: T) => {
    setShown(next);
    setClosing(false);
  }, []);
  const close = useCallback(() => setClosing(true), []);

  // It stays until it has slid out, unless something else is opened meanwhile.
  useEffect(() => {
    if (!closing) return;
    const timer = setTimeout(() => {
      setShown(null);
      setClosing(false);
    }, SLIDE_MS);
    return () => clearTimeout(timer);
  }, [closing]);

  return { shown, closing, open, close };
}

/** Slides in beside the page, or over it on a small screen. */
export function SidePanel({
  label,
  closing,
  onClose,
  children,
}: {
  label: string;
  /** It is sliding out, and removed after that. */
  closing: boolean;
  onClose: () => void;
  children: ReactNode;
}) {
  const panel = useRef<HTMLElement | null>(null);
  // So the keyboard and screen readers continue here, and go back afterwards.
  useEffect(() => {
    const before = document.activeElement;
    // Scrolling to it would skip the slide.
    panel.current?.focus({ preventScroll: true });
    return () => {
      if (before instanceof HTMLElement) before.focus();
    };
  }, []);

  return (
    <aside
      ref={panel}
      tabIndex={-1}
      inert={closing}
      aria-label={label}
      onKeyDown={(event) => {
        if (event.key === "Escape") onClose();
      }}
      // Beside the page, a negative margin as wide as the panel puts it just out of view, so
      // the page grows as it leaves. On a small screen it slides over the page.
      className={`fixed inset-0 z-20 overflow-y-auto bg-surface p-4 outline-none transition-[translate,margin] duration-250 ease-out motion-reduce:transition-none lg:static lg:w-[min(50%,48rem)] lg:shrink-0 lg:border-l lg:border-line starting:max-lg:translate-x-full starting:lg:-mr-[min(50%,48rem)] ${closing ? "max-lg:translate-x-full lg:-mr-[min(50%,48rem)]" : ""}`}
    >
      {children}
    </aside>
  );
}

/** The title of what is open, and what you can do with it. */
export function PanelHeader({
  title,
  fileUrl,
  onClose,
  children,
}: {
  title: string;
  /** The original file. */
  fileUrl: string;
  onClose: () => void;
  /** More buttons. */
  children?: ReactNode;
}) {
  return (
    <div className="flex items-center gap-1">
      <p className="min-w-0 flex-1 font-medium wrap-anywhere">{title}</p>
      {children}
      <a
        href={fileUrl}
        target="_blank"
        rel="noreferrer"
        aria-label="Open file"
        title="Open file"
        className={panelButton}
      >
        <Icon name="external" />
      </a>
      <button
        type="button"
        aria-label="Close"
        title="Close"
        onClick={onClose}
        className={panelButton}
      >
        <Icon name="close" />
      </button>
    </div>
  );
}
