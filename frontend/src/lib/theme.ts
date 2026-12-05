export type Theme = "dark" | "light";

// Legacy light preferences are accepted but the application shell is now fixed black.
export function getStoredTheme(): Theme { return "dark"; }
export function applyTheme(theme: Theme) {
  if (typeof document === "undefined") return;
  const resolved = theme === "light" ? "dark" : theme;
  document.documentElement.setAttribute("data-theme", resolved);
  try { window.localStorage.setItem("theme", resolved); } catch { /* storage unavailable */ }
}
export const THEME_INIT_SCRIPT = "(function(){document.documentElement.setAttribute('data-theme','dark')})();";
