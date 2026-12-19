export type ThemePreference = "light" | "dark" | "system"

const THEME_STORAGE_KEY = "urnetwork_reroll_theme"
const DARK_MEDIA_QUERY = "(prefers-color-scheme: dark)"

export function detectInitialTheme(): ThemePreference {
  if (typeof window !== "undefined") {
    try {
      const saved = window.localStorage.getItem(THEME_STORAGE_KEY)
      if (saved === "light" || saved === "dark" || saved === "system") {
        return saved
      }
    } catch {
      // Ignore storage access errors in restricted contexts.
    }
  }
  return "system"
}

export function persistTheme(theme: ThemePreference): void {
  if (typeof window === "undefined") return
  try {
    window.localStorage.setItem(THEME_STORAGE_KEY, theme)
  } catch {
    // Ignore storage access errors.
  }
}

export function resolveIsDark(theme: ThemePreference): boolean {
  if (theme === "dark") return true
  if (theme === "light") return false
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return false
  }
  return window.matchMedia(DARK_MEDIA_QUERY).matches
}

export function applyThemeToDocument(theme: ThemePreference): boolean {
  const isDark = resolveIsDark(theme)
  if (typeof document !== "undefined") {
    const root = document.documentElement
    root.classList.toggle("dark", isDark)
    root.style.colorScheme = isDark ? "dark" : "light"
  }
  return isDark
}

export function subscribeSystemThemeChange(
  onChange: (isDark: boolean) => void
): () => void {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return () => {}
  }
  const media = window.matchMedia(DARK_MEDIA_QUERY)
  const handler = (event: MediaQueryListEvent) => {
    onChange(event.matches)
  }
  if (typeof media.addEventListener === "function") {
    media.addEventListener("change", handler)
    return () => {
      media.removeEventListener("change", handler)
    }
  }
  return () => {}
}
