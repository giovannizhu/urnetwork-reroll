import { AlertTriangleIcon, ShieldIcon } from "lucide-react"

import { Separator } from "@/components/ui/separator"
import { dictionaries, type Locale } from "@/lib/i18n"

interface FooterProps {
  locale: Locale
  idleMinutes?: number
}

function formatZeroPersistenceCopy(
  template: string,
  locale: Locale,
  idleMinutes?: number
): string {
  if (
    typeof idleMinutes !== "number" ||
    !Number.isFinite(idleMinutes) ||
    idleMinutes <= 0
  ) {
    return template
  }

  const minutes = Math.max(1, Math.round(idleMinutes))
  if (locale === "zh") {
    return template.replace(/15\s*分钟/, `${minutes} 分钟`)
  }
  return template.replace(
    /\b15 minutes\b/,
    `${minutes} ${minutes === 1 ? "minute" : "minutes"}`
  )
}

export function Footer({ locale, idleMinutes }: FooterProps) {
  const t = dictionaries[locale].app
  const zeroPersistenceCopy = formatZeroPersistenceCopy(
    t.footerZeroPersistence,
    locale,
    idleMinutes
  )

  return (
    <footer className="mt-auto w-full">
      <Separator />
      <div className="mx-auto flex w-full max-w-3xl flex-col gap-2.5 px-4 py-6 text-xs leading-relaxed text-muted-foreground">
        <div className="flex items-start gap-2">
          <AlertTriangleIcon
            className="mt-0.5 size-3.5 shrink-0"
            aria-hidden="true"
          />
          <p className="text-pretty">{t.footerDisclaimerUnofficial}</p>
        </div>
        <div className="flex items-start gap-2">
          <ShieldIcon
            className="mt-0.5 size-3.5 shrink-0"
            aria-hidden="true"
          />
          <p className="text-pretty tabular-nums">{zeroPersistenceCopy}</p>
        </div>
        <p className="text-pretty">{t.footerTosNotice}</p>
      </div>
    </footer>
  )
}
