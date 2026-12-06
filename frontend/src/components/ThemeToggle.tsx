"use client";
// Switches between the dark and light themes. The choice is a cookie, so the server renders the right
// theme from the first byte (layout.tsx) and the page never flashes the wrong one (ARCHITECTURE §12).
import { Icon } from "@/components/Icon";

export function ThemeToggle() {
  function toggle() {
    const next = document.documentElement.dataset.theme === "light" ? "dark" : "light";
    document.documentElement.dataset.theme = next;
    document.cookie = `theme=${next}; path=/; max-age=31536000; samesite=lax`;
  }

  return (
    <button type="button" className="icon-btn" onClick={toggle} aria-label="Switch theme" title="Switch theme">
      <span className="when-dark">
        <Icon name="sun" />
      </span>
      <span className="when-light">
        <Icon name="moon" />
      </span>
    </button>
  );
}
