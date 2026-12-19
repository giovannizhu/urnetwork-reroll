import {
  GlobeIcon,
  MonitorIcon,
  MoonIcon,
  ShieldCheckIcon,
  SunIcon,
} from "lucide-react"

import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { dictionaries, type Locale } from "@/lib/i18n"
import type { ThemePreference } from "@/lib/theme"

interface HeaderProps {
  locale: Locale
  onLocaleChange: (locale: Locale) => void
  theme: ThemePreference
  onThemeChange: (theme: ThemePreference) => void
}

export function Header({
  locale,
  onLocaleChange,
  theme,
  onThemeChange,
}: HeaderProps) {
  const t = dictionaries[locale].app

  return (
    <header className="border-b border-border bg-card">
      <div className="mx-auto flex w-full max-w-3xl flex-col gap-2 px-4 py-2.5 sm:flex-row sm:items-center sm:justify-between sm:gap-4 sm:py-3.5">
        <div className="flex min-w-0 items-center gap-2.5 sm:gap-3">
          <div className="flex size-8 shrink-0 items-center justify-center rounded-lg border border-primary/15 bg-primary text-primary-foreground shadow-2xs sm:size-9">
            <ShieldCheckIcon className="size-4 sm:size-5" aria-hidden="true" />
          </div>
          <div className="flex min-w-0 flex-col gap-0.5">
            <h1 className="text-lg font-semibold leading-tight tracking-tight text-balance text-foreground sm:text-xl">
              {t.title}
            </h1>
            <p className="hidden text-xs text-muted-foreground sm:block">
              {t.subtitle}
            </p>
          </div>
        </div>

        <div className="flex shrink-0 items-center justify-between gap-2 sm:justify-end">
          <ToggleGroup
            type="single"
            variant="outline"
            size="sm"
            spacing={0}
            value={theme}
            onValueChange={(value) => {
              if (value === "light" || value === "dark" || value === "system") {
                onThemeChange(value)
              }
            }}
            aria-label={t.themeLabel}
            data-testid="theme-toggle"
          >
            <ToggleGroupItem
              value="light"
              aria-label={t.themeLight}
              title={t.themeLight}
              data-testid="theme-option-light"
              className="h-10 min-h-10 gap-1.5 px-2 text-xs sm:h-7 sm:min-h-7"
            >
              <SunIcon className="size-3.5" aria-hidden="true" />
              <span>{t.themeLight}</span>
            </ToggleGroupItem>
            <ToggleGroupItem
              value="dark"
              aria-label={t.themeDark}
              title={t.themeDark}
              data-testid="theme-option-dark"
              className="h-10 min-h-10 gap-1.5 px-2 text-xs sm:h-7 sm:min-h-7"
            >
              <MoonIcon className="size-3.5" aria-hidden="true" />
              <span>{t.themeDark}</span>
            </ToggleGroupItem>
            <ToggleGroupItem
              value="system"
              aria-label={t.themeSystem}
              title={t.themeSystem}
              data-testid="theme-option-system"
              className="h-10 min-h-10 gap-1.5 px-2 text-xs sm:h-7 sm:min-h-7"
            >
              <MonitorIcon className="size-3.5" aria-hidden="true" />
              <span>{t.themeSystem}</span>
            </ToggleGroupItem>
          </ToggleGroup>

          <div className="flex items-center gap-1.5">
            <GlobeIcon
              className="hidden size-3.5 text-muted-foreground sm:block"
              aria-hidden="true"
            />
            <ToggleGroup
              type="single"
              variant="outline"
              size="sm"
              spacing={0}
              value={locale}
              onValueChange={(value) => {
                if (value === "zh" || value === "en") {
                  onLocaleChange(value)
                }
              }}
              aria-label={t.langLabel}
            >
              <ToggleGroupItem
                value="zh"
                aria-label="中文"
                className="h-10 min-h-10 px-2.5 text-xs sm:h-7 sm:min-h-7 sm:px-2"
              >
                中文
              </ToggleGroupItem>
              <ToggleGroupItem
                value="en"
                aria-label="English"
                className="h-10 min-h-10 px-2.5 text-xs sm:h-7 sm:min-h-7 sm:px-2"
              >
                EN
              </ToggleGroupItem>
            </ToggleGroup>
          </div>
        </div>
      </div>
    </header>
  )
}
