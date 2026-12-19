import { useState } from "react"
import {
  ActivityIcon,
  CheckCircle2Icon,
  ChevronDownIcon,
  ShieldAlertIcon,
} from "lucide-react"

import { DiagnosticBadges } from "@/components/DiagnosticBadges"
import { CopyableCodeStrip, ResultCard } from "@/components/ResultCard"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import { Separator } from "@/components/ui/separator"
import { Skeleton } from "@/components/ui/skeleton"
import { Spinner } from "@/components/ui/spinner"
import type { ExitReport, HuntSucceededPayload, ProxySummary } from "@/lib/api"
import {
  dictionaries,
  formatProxyCreatedAt,
  translateErrorCode,
  type Locale,
} from "@/lib/i18n"
import { cn } from "@/lib/utils"

interface ExistingProxyPanelProps {
  locale: Locale
  proxies: ProxySummary[]
  proMultiProxyBlocked: boolean
  isCheckingProxy: boolean
  checkReport: ExitReport | null
  checkErrorCode: string | null
  onCheckProxy: () => Promise<void>
  huntResult?: HuntSucceededPayload | null
  sessionConnected?: boolean
  isHunting?: boolean
  onRollAgain?: () => void
}

export function ExistingProxyPanel({
  locale,
  proxies,
  proMultiProxyBlocked,
  isCheckingProxy,
  checkReport,
  checkErrorCode,
  onCheckProxy,
  huntResult = null,
  sessionConnected = true,
  isHunting = false,
  onRollAgain,
}: ExistingProxyPanelProps) {
  const [copiedKey, setCopiedKey] = useState<string | null>(null)
  const [copyErrorKey, setCopyErrorKey] = useState<string | null>(null)
  const [legacyOpen, setLegacyOpen] = useState(false)
  const t = dictionaries[locale].proxy

  if (huntResult) {
    return (
      <ResultCard
        locale={locale}
        result={huntResult}
        sessionConnected={sessionConnected}
        isCheckingProxy={isCheckingProxy}
        isHunting={isHunting}
        checkErrorCode={checkErrorCode}
        onRecheckProxy={onCheckProxy}
        onRollAgain={onRollAgain ?? (() => {})}
      />
    )
  }

  async function handleCopy(text: string, key: string) {
    try {
      if (!navigator.clipboard?.writeText) {
        throw new Error("Clipboard API unavailable")
      }
      await navigator.clipboard.writeText(text)
      setCopyErrorKey((prev) => (prev === key ? null : prev))
      setCopiedKey(key)
      window.setTimeout(() => {
        setCopiedKey((prev) => (prev === key ? null : prev))
      }, 2000)
    } catch {
      setCopiedKey((prev) => (prev === key ? null : prev))
      setCopyErrorKey(key)
    }
  }

  if (proMultiProxyBlocked || proxies.length > 1) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>{t.overviewTitle}</CardTitle>
          <CardDescription>{t.overviewDescription}</CardDescription>
          <CardAction>
            <Badge variant="destructive">{t.countLabel(proxies.length)}</Badge>
          </CardAction>
        </CardHeader>
        <CardContent className="flex min-w-0 flex-col gap-4">
          <Alert variant="destructive">
            <ShieldAlertIcon />
            <AlertTitle>{t.proMultiProxyTitle}</AlertTitle>
            <AlertDescription>{t.proMultiProxyDesc}</AlertDescription>
          </Alert>

          <div className="flex min-w-0 flex-col gap-2">
            {proxies.map((proxy) => {
              const formattedCreatedAt = formatProxyCreatedAt(
                proxy.created_at,
                locale
              )
              return (
                <div
                  key={proxy.client_id}
                  className="flex min-w-0 flex-col gap-1.5 rounded-lg border border-border bg-muted/40 p-3 text-sm"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="truncate font-medium text-foreground">
                      {proxy.description || proxy.client_id}
                    </span>
                    {formattedCreatedAt && (
                      <time
                        dateTime={proxy.created_at ?? undefined}
                        title={proxy.created_at ?? undefined}
                        className="shrink-0 text-xs text-muted-foreground tabular-nums"
                      >
                        {formattedCreatedAt}
                      </time>
                    )}
                  </div>
                  <code className="block overflow-x-auto font-mono text-xs whitespace-nowrap text-muted-foreground select-all">
                    {proxy.https_proxy_url}
                  </code>
                </div>
              )
            })}
          </div>
        </CardContent>
      </Card>
    )
  }

  if (proxies.length === 0) {
    return (
      <Card size="sm">
        <CardHeader>
          <CardTitle>{t.overviewTitle}</CardTitle>
          <CardDescription>{t.overviewDescription}</CardDescription>
          <CardAction>
            <Badge variant="secondary">{t.countLabel(0)}</Badge>
          </CardAction>
        </CardHeader>
        <CardContent>
          <Alert role="status">
            <CheckCircle2Icon className="text-status-pass" />
            <AlertTitle>{t.noneReadyTitle}</AlertTitle>
            <AlertDescription>{t.noneReadyDesc}</AlertDescription>
          </Alert>
        </CardContent>
      </Card>
    )
  }

  const proxy = proxies[0]
  const formattedCreatedAt = formatProxyCreatedAt(proxy.created_at, locale)

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t.currentTitle}</CardTitle>
        <CardDescription>
          {proxy.description || t.overviewDescription}
        </CardDescription>
        <CardAction>
          <Badge variant="outline">{t.countLabel(1)}</Badge>
        </CardAction>
      </CardHeader>

      <CardContent className="flex min-w-0 flex-col gap-4">
        <CopyableCodeStrip
          label={t.httpsUrlLabel}
          value={proxy.https_proxy_url}
          copyLabel={t.copyUrl}
          copiedLabel={t.copied}
          copyFailedLabel={t.copyFailed}
          isCopied={copiedKey === "https"}
          hasCopyError={copyErrorKey === "https"}
          onCopy={() => void handleCopy(proxy.https_proxy_url, "https")}
        />

        {formattedCreatedAt && (
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
            <span>{t.createdAtLabel}</span>
            <time
              dateTime={proxy.created_at ?? undefined}
              title={proxy.created_at ?? undefined}
              className="tabular-nums"
            >
              {formattedCreatedAt}
            </time>
          </div>
        )}

        <div className="flex flex-col gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              variant="secondary"
              className="min-h-11 sm:min-h-9"
              disabled={isCheckingProxy || isHunting}
              onClick={() => void onCheckProxy()}
            >
              {isCheckingProxy ? (
                <Spinner data-icon="inline-start" />
              ) : (
                <ActivityIcon data-icon="inline-start" />
              )}
              {isCheckingProxy
                ? t.checking
                : checkReport
                  ? t.recheck
                  : t.checkCurrent}
            </Button>
          </div>
          <p className="text-xs text-muted-foreground">
            {t.nonDestructiveHint}
          </p>
        </div>

        {checkErrorCode && (
          <Alert variant="destructive">
            <ShieldAlertIcon />
            <AlertDescription>
              {translateErrorCode(locale, checkErrorCode)}
            </AlertDescription>
          </Alert>
        )}

        {isCheckingProxy && !checkReport && (
          <div className="flex flex-col gap-2">
            <Separator />
            <Skeleton className="h-5 w-40" />
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <Skeleton className="h-16 w-full" />
              <Skeleton className="h-16 w-full" />
              <Skeleton className="h-16 w-full" />
              <Skeleton className="h-16 w-full" />
            </div>
          </div>
        )}

        {checkReport && (
          <DiagnosticBadges locale={locale} report={checkReport} />
        )}

        {(proxy.http_basic_url || proxy.curl_command) && (
          <>
            <Separator />
            <Collapsible open={legacyOpen} onOpenChange={setLegacyOpen}>
              <CollapsibleTrigger asChild>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="min-h-10 w-full justify-between sm:min-h-7"
                >
                  <span>{t.legacyDetailsToggle}</span>
                  <ChevronDownIcon
                    data-icon="inline-end"
                    className={cn(
                      "transition-transform",
                      legacyOpen && "rotate-180"
                    )}
                  />
                </Button>
              </CollapsibleTrigger>
              <CollapsibleContent className="mt-3 flex min-w-0 flex-col gap-3">
                {proxy.http_basic_url && (
                  <CopyableCodeStrip
                    label={t.httpBasicLabel}
                    value={proxy.http_basic_url}
                    copyLabel={t.copyUrl}
                    copiedLabel={t.copied}
                    copyFailedLabel={t.copyFailed}
                    isCopied={copiedKey === "http"}
                    hasCopyError={copyErrorKey === "http"}
                    onCopy={() =>
                      void handleCopy(proxy.http_basic_url ?? "", "http")
                    }
                  />
                )}
                {proxy.curl_command && (
                  <CopyableCodeStrip
                    label={t.curlCommandLabel}
                    value={proxy.curl_command}
                    copyLabel={t.copyUrl}
                    copiedLabel={t.copied}
                    copyFailedLabel={t.copyFailed}
                    isCopied={copiedKey === "curl"}
                    hasCopyError={copyErrorKey === "curl"}
                    onCopy={() =>
                      void handleCopy(proxy.curl_command ?? "", "curl")
                    }
                  />
                )}
              </CollapsibleContent>
            </Collapsible>
          </>
        )}
      </CardContent>

      <CardFooter className="font-mono text-xs text-muted-foreground">
        {t.clientIdLabel}: {proxy.client_id}
      </CardFooter>
    </Card>
  )
}
