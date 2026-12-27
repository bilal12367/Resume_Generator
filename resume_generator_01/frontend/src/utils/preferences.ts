export type AppTheme = "resident-evil" | "modern";

const THEME_STORAGE_KEY = "ats_studio_theme";
const SOUND_STORAGE_KEY = "ats_studio_sound_enabled";

export function loadSavedTheme(): AppTheme {
  if (typeof window === "undefined") return "resident-evil";
  try {
    const val = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (val === "modern" || val === "resident-evil") {
      return val;
    }
  } catch {
    // Ignore storage access errors
  }
  return "resident-evil";
}

export function saveThemePreference(theme: AppTheme): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(THEME_STORAGE_KEY, theme);
  } catch {
    // Ignore storage access errors
  }
  document.documentElement.setAttribute("data-theme", theme);
}

export function loadSavedSoundEnabled(): boolean {
  if (typeof window === "undefined") return true;
  try {
    const val = window.localStorage.getItem(SOUND_STORAGE_KEY);
    if (val === "false") return false;
    if (val === "true") return true;
  } catch {
    // Ignore storage access errors
  }
  return true;
}

export function saveSoundPreference(enabled: boolean): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(SOUND_STORAGE_KEY, enabled ? "true" : "false");
  } catch {
    // Ignore storage access errors
  }
}
