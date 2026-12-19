import { useState } from "react"
import {
  ActivityIcon,
  AlertCircleIcon,
  AlertTriangleIcon,
  CheckIcon,
  ChevronDownIcon,
  CopyIcon,
  RefreshCwIcon,
  ShieldAlertIcon,
  ShieldCheckIcon,
} from "lucide-react"

import { DiagnosticBadges } from "@/components/DiagnosticBadges"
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
import { Spinner } from "@/components/ui/spinner"
import type { HuntSucceededPayload } from "@/lib/api"
import {
  dictionaries,
  formatProxyCreatedAt,
  translateErrorCode,
  type Locale,
} from "@/lib/i18n"
import { cn } from "@/lib/utils"

export interface CopyableCodeStripProps {
  label: string
  value: string
  copyLabel: string
  copiedLabel: string
  copyFailedLabel: string
  isCopied: boolean
  hasCopyError: boolean
  onCopy: () => void
  primaryButton?: boolean
  codeTestId?: string
  buttonTestId?: string
}

export function CopyableCodeStrip({
  label,
  value,
  copyLabel,
  copiedLabel,
  copyFailedLabel,
  isCopied,
  hasCopyError,
  onCopy,
  primaryButton = false,
  codeTestId,
  buttonTestId,
}: CopyableCodeStripProps) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <span className="text-xs font-medium text-muted-foreground">{label}</span>
      <div className="flex min-w-0 items-center gap-2 rounded-lg border border-border bg-muted/40 px-3 py-2">
        <code
          className="min-w-0 flex-1 overflow-x-auto py-0.5 font-mono text-xs whitespace-nowrap text-foreground select-all"
          data-testid={codeTestId}
        >
          {value}
        </code>
        <Button
          type="button"
          variant={primaryButton ? "default" : "outline"}
          size="sm"
          className="min-h-10 shrink-0 sm:min-h-8"
          onClick={onCopy}
          data-testid={buttonTestId}
        >
          {isCopied ? (
            <CheckIcon data-icon="inline-start" />
          ) : (
            <CopyIcon data-icon="inline-start" />
          )}
          {isCopied ? copiedLabel : copyLabel}
        </Button>
      </div>
      {hasCopyError && (
        <p
          role="status"
          className="flex items-center gap-1.5 text-xs text-status-fail-fg"
        >
          <AlertCircleIcon className="size-3.5 shrink-0" aria-hidden="true" />
          <span>{copyFailedLabel}</span>
        </p>
      )}
    </div>
  )
}

export interface ResultCardProps {
  locale: Locale
  result: HuntSucceededPayload
  sessionConnected: boolean
  isCheckingProxy: boolean
  isHunting: boolean
  checkErrorCode?: string | null
  onRecheckProxy: () => Promise<void>
  onRollAgain: () => void
}

export function ResultCard({
  locale,
  result,
  sessionConnected,
  isCheckingProxy,
  isHunting,
  checkErrorCode = null,
  onRecheckProxy,
  onRollAgain,
}: ResultCardProps) {
  const [copiedKey, setCopiedKey] = useState<string | null>(null)
  const [copyErrorKey, setCopyErrorKey] = useState<string | null>(null)
  const [legacyOpen, setLegacyOpen] = useState(false)
  const t = dictionaries[locale].hunt
  const p = dictionaries[locale].proxy
  const s = dictionaries[locale].screening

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

  const {
    proxy,
    report,
    roll_number: rollNumber,
    session_revoked: sessionRevoked,
  } = result

  const isPassed = report.passed
  const headerTitle = isPassed
    ? t.resultTitle
    : report.exit_drift
      ? t.resultExitDriftTitle
      : t.resultNonResidentialTitle
  const headerSubtitle = isPassed
    ? t.resultSubtitle(rollNumber)
    : t.resultRecheckFailedSubtitle(rollNumber)
  const headerBadgeText = isPassed
    ? s.residentialBadge
    : report.exit_drift
      ? s.exitDriftBadge
      : s.nonResidentialBadge

  const formattedCreatedAt = formatProxyCreatedAt(proxy.created_at, locale)

  return (
    <Card
      className={cn(
        "ring-0",
        isPassed
          ? "border border-status-pass-border bg-status-pass-surface/20"
          : "border border-status-fail-border bg-status-fail-surface/20"
      )}
      data-testid="result-card"
    >
      <CardHeader>
        <CardTitle
          className="flex items-center gap-2"
          data-testid="result-card-title"
        >
          {isPassed ? (
            <ShieldCheckIcon
              className="size-5 shrink-0 text-status-pass"
              aria-hidden="true"
            />
          ) : report.exit_drift ? (
            <AlertTriangleIcon
              className="size-5 shrink-0 text-status-fail"
              aria-hidden="true"
            />
          ) : (
            <ShieldAlertIcon
              className="size-5 shrink-0 text-status-fail"
              aria-hidden="true"
            />
          )}
          <span>{headerTitle}</span>
        </CardTitle>
        <CardDescription>{headerSubtitle}</CardDescription>
        <CardAction>
          <Badge
            variant={isPassed ? "outline" : "destructive"}
            className={
              isPassed
                ? "border-status-pass-border bg-status-pass-surface text-status-pass-fg"
                : undefined
            }
            data-testid="result-card-status-badge"
          >
            {headerBadgeText}
          </Badge>
        </CardAction>
      </CardHeader>

      <CardContent className="flex min-w-0 flex-col gap-4">
        <CopyableCodeStrip
          label={p.httpsUrlLabel}
          value={proxy.https_proxy_url}
          copyLabel={t.copyHttpsProxy}
          copiedLabel={t.copied}
          copyFailedLabel={p.copyFailed}
          isCopied={copiedKey === "https"}
          hasCopyError={copyErrorKey === "https"}
          onCopy={() => void handleCopy(proxy.https_proxy_url, "https")}
          primaryButton
          codeTestId="result-https-proxy-url"
          buttonTestId="copy-https-proxy-button"
        />

        {formattedCreatedAt && (
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
            <span>{p.createdAtLabel}</span>
            <time
              dateTime={proxy.created_at ?? undefined}
              title={proxy.created_at ?? undefined}
              className="tabular-nums"
            >
              {formattedCreatedAt}
            </time>
          </div>
        )}

        {sessionRevoked && (
          <Alert
            role="status"
            className="border-status-pass-border bg-status-pass-surface/40"
            data-testid="result-session-revoked-alert"
          >
            <ShieldCheckIcon className="text-status-pass" />
            <AlertTitle>{t.resultSessionRevokedTitle}</AlertTitle>
            <AlertDescription>{t.resultSessionRevokedDesc}</AlertDescription>
          </Alert>
        )}

        {checkErrorCode && (
          <Alert variant="destructive">
            <ShieldAlertIcon />
            <AlertDescription>
              {translateErrorCode(locale, checkErrorCode)}
            </AlertDescription>
          </Alert>
        )}

        {(proxy.http_basic_url || proxy.curl_command) && (
          <Collapsible open={legacyOpen} onOpenChange={setLegacyOpen}>
            <CollapsibleTrigger asChild>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="min-h-10 w-full justify-between sm:min-h-7"
                data-testid="result-legacy-toggle"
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
                  copyLabel={p.copyUrl}
                  copiedLabel={t.copied}
                  copyFailedLabel={p.copyFailed}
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
                  copyLabel={p.copyUrl}
                  copiedLabel={t.copied}
                  copyFailedLabel={p.copyFailed}
                  isCopied={copiedKey === "curl"}
                  hasCopyError={copyErrorKey === "curl"}
                  onCopy={() =>
                    void handleCopy(proxy.curl_command ?? "", "curl")
                  }
                />
              )}
            </CollapsibleContent>
          </Collapsible>
        )}

        <DiagnosticBadges locale={locale} report={report} />

        {sessionConnected && (
          <>
            <Separator />
            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="button"
                variant="secondary"
                className="min-h-10 sm:min-h-8"
                disabled={isCheckingProxy || isHunting}
                onClick={() => void onRecheckProxy()}
              >
                {isCheckingProxy ? (
                  <Spinner data-icon="inline-start" />
                ) : (
                  <ActivityIcon data-icon="inline-start" />
                )}
                {isCheckingProxy ? t.recheckingProxy : t.recheckProxy}
              </Button>

              <Button
                type="button"
                variant="outline"
                className="min-h-10 sm:min-h-8"
                disabled={isHunting || isCheckingProxy}
                onClick={onRollAgain}
              >
                <RefreshCwIcon data-icon="inline-start" />
                {t.rollAgain}
              </Button>
            </div>
          </>
        )}
      </CardContent>

      <CardFooter className="font-mono text-xs text-muted-foreground">
        {p.clientIdLabel}: {proxy.client_id}
      </CardFooter>
    </Card>
  )
}
