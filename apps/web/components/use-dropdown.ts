"use client";

import { type KeyboardEvent, useEffect, useRef, useState } from "react";

/** Something that opens below or above its button. A click elsewhere or Escape closes it.
 * Give `area` and `onKeyDown` to the element around both. */
export function useDropdown() {
  const [open, setOpen] = useState(false);
  const area = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    function closeOutside(event: PointerEvent) {
      if (!area.current?.contains(event.target as Node)) setOpen(false);
    }
    document.addEventListener("pointerdown", closeOutside);
    return () => document.removeEventListener("pointerdown", closeOutside);
  }, [open]);

  function onKeyDown(event: KeyboardEvent) {
    if (event.key === "Escape") setOpen(false);
  }

  return { open, setOpen, area, onKeyDown };
}
