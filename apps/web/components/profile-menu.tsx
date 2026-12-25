"use client";

import { Icon, type IconName } from "@/components/icons";
import { useDropdown } from "@/components/use-dropdown";

const ITEMS: { label: string; icon: IconName }[] = [
  { label: "Profile", icon: "person" },
  { label: "About Developer", icon: "code" },
  { label: "Sign Out", icon: "signOut" },
];

/** Only the look of it for now: there are no accounts yet, so choosing an item just closes
 * the menu. */
export function ProfileMenu() {
  const { open, setOpen, area, onKeyDown } = useDropdown();
  return (
    <div ref={area} onKeyDown={onKeyDown} className="relative">
      <button
        type="button"
        aria-label="Your profile"
        title="Your profile"
        aria-expanded={open}
        onClick={() => setOpen((shown) => !shown)}
        className={`flex size-8 items-center justify-center rounded-full border border-line hover:bg-line ${open ? "bg-line" : "bg-background"}`}
      >
        <Icon name="person" />
      </button>
      {open && (
        <ul className="absolute top-full right-0 z-40 mt-2 w-48 rounded-xl border border-line bg-background p-1 text-sm shadow-lg">
          {ITEMS.map(({ label, icon }) => (
            <li key={label} className="last:mt-1 last:border-t last:border-line last:pt-1">
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left hover:bg-surface"
              >
                <Icon name={icon} size={16} />
                {label}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
