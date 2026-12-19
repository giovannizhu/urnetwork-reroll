import { useState, type ReactNode } from "react"
import {
  AlertTriangleIcon,
  CheckCircle2Icon,
  ChevronDownIcon,
  GlobeIcon,
  InfoIcon,
  MinusCircleIcon,
  ShieldAlertIcon,
  ShieldCheckIcon,
  XCircleIcon,
  type LucideIcon,
} from "lucide-react"
import { cn } from "cn"

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import { Separator } from "@/components/ui/separator"
import type { ExitReport, StageOutcome, StageStatus } from "@/lib/api"
import { dictionaries, type Locale, type Messages } from "@/lib/i18n"

export interface DiagnosticBadgesProps {
  locale: Locale
  report: ExitReport
  defaultExpanded?: boolean
}

type ScreeningStatusLabelKey = Extract<
  keyof Messages["screening"],
  | "statusPass"
  | "statusFail"
  | "statusDegraded"
  | "statusUnavailable"
  | "statusInfo"
  | "statusSkipped"
>

interface StageStatusMeta {
  labelKey: ScreeningStatusLabelKey
  icon: LucideIcon
  pillClassName: string
  iconClassName: string
}

const STAGE_STATUS_META: Record<StageStatus, StageStatusMeta> = {
  pass: {
    labelKey: "statusPass",
    icon: CheckCircle2Icon,
    pillClassName:
      "border-status-pass-border bg-status-pass-surface text-status-pass-fg",
    iconClassName: "text-status-pass",
  },
  fail: {
    labelKey: "statusFail",
    icon: XCircleIcon,
    pillClassName:
      "border-status-fail-border bg-status-fail-surface text-status-fail-fg",
    iconClassName: "text-status-fail",
  },
  degraded: {
    labelKey: "statusDegraded",
    icon: AlertTriangleIcon,
    pillClassName:
      "border-status-warn-border bg-status-warn-surface text-status-warn-fg",
    iconClassName: "text-status-warn",
  },
  error: {
    labelKey: "statusUnavailable",
    icon: AlertTriangleIcon,
    pillClassName:
      "border-dashed border-status-warn-border bg-status-warn-surface text-status-warn-fg",
    iconClassName: "text-status-warn",
  },
  info: {
    labelKey: "statusInfo",
    icon: InfoIcon,
    pillClassName:
      "border-status-info-border bg-status-info-surface text-status-info-fg",
    iconClassName: "text-status-info",
  },
  skipped: {
    labelKey: "statusSkipped",
    icon: MinusCircleIcon,
    pillClassName:
      "border-dashed border-border bg-muted/35 text-muted-foreground",
    iconClassName: "text-muted-foreground",
  },
}

const PROVIDER_COPY: Record<
  Locale,
  {
    detailsToggle: string
    detailsSummary: string
    criteria: {
      single_exit: string
      ippure: string
      proxycheck: string
      scamalytics: string
      rdap: string
    }
    fraudScoreZh: (score: number) => string
  }
> = {
  en: {
    detailsToggle: "Provider Details",
    detailsSummary: "5 stages · rules & telemetry",
    criteria: {
      single_exit: "Gate · ≥3/5 consistent probes",
      ippure: "Gate · Residential, non-broadcast",
      proxycheck: "Gate · risk ≤ 33, non-proxy",
      scamalytics: "Info only · fraud score",
      rdap: "Info only · native RIR registry",
    },
    fraudScoreZh: (score) => `fraudScore: ${score}`,
  },
  zh: {
    detailsToggle: "检测服务商详情",
    detailsSummary: "5 项阶段 · 判定规则与指标",
    criteria: {
      single_exit: "必过项 · ≥3/5 次一致探测",
      ippure: "必过项 · 家宽且非广播段",
      proxycheck: "必过项 · 风险 ≤ 33 且非代理",
      scamalytics: "仅供参考 · 欺诈评分",
      rdap: "仅供参考 · 归属 RIR 注册机构",
    },
    fraudScoreZh: (score) => `欺诈分: ${score}`,
  },
}

function numberFromRecord(
  record: Record<string, unknown> | undefined,
  key: string
): number | null {
  if (!record) return null
  const value = record[key]
  return typeof value === "number" && Number.isFinite(value) ? value : null
}

function StatusPill({
  status,
  locale,
}: {
  status: StageStatus
  locale: Locale
}) {
  const meta = STAGE_STATUS_META[status]
  const Icon = meta.icon
  const labelText = dictionaries[locale].screening[meta.labelKey]

  return (
    <span
      className={cn(
        "inline-flex shrink-0 items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium whitespace-nowrap",
        meta.pillClassName
      )}
    >
      <Icon
        className={cn("size-3 shrink-0", meta.iconClassName)}
        aria-hidden="true"
      />
      <span>{labelText}</span>
    </span>
  )
}

function TelemetryChip({
  tone = "neutral",
  mono = false,
  children,
}: {
  tone?: "neutral" | "pass" | "fail" | "info"
  mono?: boolean
  children: ReactNode
}) {
  const toneClass =
    tone === "pass"
      ? "border-status-pass-border bg-status-pass-surface text-status-pass-fg"
      : tone === "fail"
        ? "border-status-fail-border bg-status-fail-surface text-status-fail-fg"
        : tone === "info"
          ? "border-status-info-border bg-status-info-surface text-status-info-fg"
          : "border-border bg-muted/40 text-foreground"

  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-xs tabular-nums",
        mono && "font-mono",
        toneClass
      )}
    >
      {children}
    </span>
  )
}

function ProviderRow({
  label,
  criteriaHint,
  outcome,
  locale,
  children,
}: {
  label: string
  criteriaHint: string
  outcome: StageOutcome | undefined
  locale: Locale
  children?: ReactNode
}) {
  const status: StageStatus = outcome?.status ?? "skipped"
  const hasDetails = status !== "skipped" && Boolean(children)

  return (
    <div className="grid grid-cols-1 gap-2 px-1 py-2.5 sm:grid-cols-[minmax(0,12.5rem)_minmax(0,1fr)_auto] sm:items-center sm:gap-3">
      <div className="flex items-start justify-between gap-2 sm:block">
        <div className="min-w-0">
          <div className="text-xs font-semibold text-foreground">{label}</div>
          <div className="text-xs text-muted-foreground">{criteriaHint}</div>
        </div>
        <div className="sm:hidden">
          <StatusPill status={status} locale={locale} />
        </div>
      </div>

      <div className="flex min-w-0 flex-wrap items-center gap-1.5">
        {hasDetails ? (
          children
        ) : (
          <span className="font-mono text-xs text-muted-foreground">—</span>
        )}
      </div>

      <div className="hidden sm:flex sm:justify-end">
        <StatusPill status={status} locale={locale} />
      </div>
    </div>
  )
}

export function DiagnosticBadges({
  locale,
  report,
  defaultExpanded = false,
}: DiagnosticBadgesProps) {
  const [detailsOpen, setDetailsOpen] = useState(defaultExpanded)
  const s = dictionaries[locale].screening
  const copy = PROVIDER_COPY[locale]
  const { stages, diagnostics } = report

  const singleExit = stages.single_exit
  const ippure = stages.ippure
  const proxycheck = stages.proxycheck
  const scamalytics = stages.scamalytics
  const rdap = stages.rdap

  const probesOk = numberFromRecord(singleExit?.data, "succeeded") ?? 0
  const probesTotal = numberFromRecord(singleExit?.data, "total") ?? 5

  const locationParts = [report.city, report.region, report.country_code].filter(
    (part): part is string => Boolean(part && part.trim())
  )

  const hasIppureDetails =
    ippure !== undefined &&
    ippure.status !== "skipped" &&
    ippure.status !== "error" &&
    (diagnostics.ippure_is_residential !== null ||
      diagnostics.ippure_is_broadcast !== null ||
      diagnostics.ippure_fraud_score !== null)

  const hasProxycheckDetails =
    proxycheck !== undefined &&
    proxycheck.status !== "skipped" &&
    proxycheck.status !== "error" &&
    proxycheck.status !== "degraded" &&
    (Boolean(diagnostics.proxycheck_type) ||
      diagnostics.proxycheck_risk !== null ||
      Boolean(diagnostics.proxycheck_proxy) ||
      diagnostics.proxycheck_devices_address !== null ||
      diagnostics.proxycheck_devices_subnet !== null)

  const hasScamalyticsDetails =
    scamalytics !== undefined &&
    scamalytics.status !== "skipped" &&
    scamalytics.status !== "error" &&
    diagnostics.scamalytics_score !== null

  const hasRdapDetails =
    rdap !== undefined &&
    rdap.status !== "skipped" &&
    rdap.status !== "error" &&
    Boolean(diagnostics.rdap_port43)

  const stageSummaryItems: Array<{
    key: string
    label: string
    status: StageStatus
  }> = [
    {
      key: "single_exit",
      label: s.singleExitLock,
      status: singleExit?.status ?? "skipped",
    },
    {
      key: "ippure",
      label: s.ippure,
      status: ippure?.status ?? "skipped",
    },
    {
      key: "proxycheck",
      label: s.proxycheck,
      status: proxycheck?.status ?? "skipped",
    },
    {
      key: "scamalytics",
      label: s.scamalytics,
      status: scamalytics?.status ?? "skipped",
    },
    {
      key: "rdap",
      label: s.rdap,
      status: rdap?.status ?? "skipped",
    },
  ]

  return (
    <div className="flex flex-col gap-3.5" data-testid="diagnostic-badges">
      <Separator />

      {/* Tier 1: Exit Verdict & Summary Strip (always visible) */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-sm font-semibold tracking-tight text-foreground">
          {s.title}
        </span>
        <div className="flex flex-wrap items-center gap-1.5">
          <span
            className={cn(
              "inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-medium",
              report.passed
                ? "border-status-pass-border bg-status-pass-surface text-status-pass-fg"
                : "border-status-fail-border bg-status-fail-surface text-status-fail-fg"
            )}
          >
            {report.passed ? (
              <ShieldCheckIcon
                className="size-3.5 shrink-0 text-status-pass"
                aria-hidden="true"
              />
            ) : (
              <ShieldAlertIcon
                className="size-3.5 shrink-0 text-status-fail"
                aria-hidden="true"
              />
            )}
            <span>
              {report.passed ? s.residentialBadge : s.nonResidentialBadge}
            </span>
          </span>
          {report.exit_drift && (
            <span className="inline-flex items-center gap-1 rounded-full border border-status-fail-border bg-status-fail-surface px-2.5 py-0.5 text-xs font-medium text-status-fail-fg">
              <AlertTriangleIcon
                className="size-3.5 shrink-0 text-status-fail"
                aria-hidden="true"
              />
              <span>{s.exitDriftBadge}</span>
            </span>
          )}
          {report.degraded && (
            <span className="inline-flex items-center gap-1 rounded-full border border-status-warn-border bg-status-warn-surface px-2.5 py-0.5 text-xs font-medium text-status-warn-fg">
              <AlertTriangleIcon
                className="size-3.5 shrink-0 text-status-warn"
                aria-hidden="true"
              />
              <span>{s.statusDegraded}</span>
            </span>
          )}
        </div>
      </div>

      {(report.ip || report.isp || locationParts.length > 0) && (
        <div className="grid grid-cols-1 divide-y divide-border/70 border-y border-border/70 bg-muted/20 text-xs sm:grid-cols-3 sm:divide-x sm:divide-y-0">
          <div className="flex flex-col gap-0.5 px-2.5 py-2">
            <span className="text-xs text-muted-foreground">
              {s.exitIpLabel}
            </span>
            <code className="truncate font-mono text-xs font-medium tabular-nums text-foreground">
              {report.ip ?? "—"}
            </code>
          </div>
          <div className="flex flex-col gap-0.5 px-2.5 py-2">
            <span className="text-xs text-muted-foreground">
              {s.ispLabel}
            </span>
            <span
              className="truncate font-medium text-foreground"
              title={
                report.isp
                  ? `${report.isp}${report.asn ? ` (${report.asn})` : ""}`
                  : undefined
              }
            >
              {report.isp ?? "—"}
              {report.asn && (
                <span className="ml-1 font-mono text-xs font-normal tabular-nums text-muted-foreground">
                  ({report.asn})
                </span>
              )}
            </span>
          </div>
          <div className="flex flex-col gap-0.5 px-2.5 py-2">
            <span className="text-xs text-muted-foreground">
              {s.locationLabel}
            </span>
            <span className="truncate font-medium text-foreground">
              {locationParts.length > 0 ? locationParts.join(", ") : "—"}
            </span>
          </div>
        </div>
      )}

      {report.exit_drift && (
        <Alert className="border-status-fail-border bg-status-fail-surface text-status-fail-fg [&>svg]:text-status-fail">
          <AlertTriangleIcon aria-hidden="true" />
          <AlertTitle className="text-status-fail-fg">
            {s.exitDriftTitle}
          </AlertTitle>
          <AlertDescription className="text-status-fail-fg">
            {singleExit?.reason === "multi_exit" && report.observed_ips.length > 1
              ? s.exitDriftMultiDesc(report.observed_ips)
              : s.exitDriftProbesDesc(probesOk, probesTotal)}
          </AlertDescription>
        </Alert>
      )}

      {report.degraded && (
        <Alert className="border-status-warn-border bg-status-warn-surface text-status-warn-fg [&>svg]:text-status-warn">
          <AlertTriangleIcon aria-hidden="true" />
          <AlertTitle className="text-status-warn-fg">
            {s.degradedTitle}
          </AlertTitle>
          <AlertDescription className="text-status-warn-fg">
            {s.degradedDesc}
          </AlertDescription>
        </Alert>
      )}

      {/* Compact 5-stage indicator strip */}
      <div
        className="grid grid-cols-2 gap-px overflow-hidden border-y border-border/70 bg-border/70 sm:grid-cols-5"
        aria-label={s.title}
      >
        {stageSummaryItems.map((item, index) => {
          const meta = STAGE_STATUS_META[item.status]
          const Icon = meta.icon
          const statusLabel = dictionaries[locale].screening[meta.labelKey]
          return (
            <div
              key={item.key}
              className={cn(
                "flex min-w-0 flex-col gap-0.5 px-2.5 py-2",
                index === stageSummaryItems.length - 1 &&
                  "col-span-2 sm:col-span-1",
                meta.pillClassName,
                "border-0"
              )}
            >
              <span className="truncate text-xs font-normal leading-tight">
                {item.label}
              </span>
              <div className="flex items-center gap-1 text-xs font-semibold leading-tight">
                <Icon
                  className={cn("size-3.5 shrink-0", meta.iconClassName)}
                  aria-hidden="true"
                />
                <span className="truncate">{statusLabel}</span>
              </div>
            </div>
          )
        })}
      </div>

      {/* Tier 2: Collapsible Provider Details */}
      <Collapsible open={detailsOpen} onOpenChange={setDetailsOpen}>
        <CollapsibleTrigger asChild>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            data-testid="diagnostic-details-toggle"
            className="w-full justify-between rounded-md bg-muted/30 px-2.5 text-xs font-medium text-foreground hover:bg-muted/55"
          >
            <span className="flex min-w-0 items-center gap-2">
              <span>{copy.detailsToggle}</span>
              <span className="hidden truncate font-normal text-muted-foreground sm:inline">
                {copy.detailsSummary}
              </span>
            </span>
            <ChevronDownIcon
              className={cn(
                "size-4 shrink-0 text-muted-foreground transition-transform duration-150",
                detailsOpen && "rotate-180"
              )}
              aria-hidden="true"
            />
          </Button>
        </CollapsibleTrigger>

        <CollapsibleContent
          forceMount
          className="mt-1.5 data-[state=closed]:hidden"
        >
          <div className="divide-y divide-border/70 border-y border-border/70">
            <ProviderRow
              label={s.singleExitLock}
              criteriaHint={copy.criteria.single_exit}
              outcome={singleExit}
              locale={locale}
            >
              {singleExit && singleExit.status !== "skipped" && (
                <>
                  <TelemetryChip
                    mono
                    tone={
                      singleExit.status === "pass"
                        ? "pass"
                        : singleExit.status === "fail"
                          ? "fail"
                          : "neutral"
                    }
                  >
                    {s.probesRatio(probesOk, probesTotal)}
                  </TelemetryChip>
                  {report.observed_ips.length > 1 && (
                    <TelemetryChip mono tone="fail">
                      {s.observedIpsLabel}: {report.observed_ips.length}
                    </TelemetryChip>
                  )}
                </>
              )}
            </ProviderRow>

            <ProviderRow
              label={s.ippure}
              criteriaHint={copy.criteria.ippure}
              outcome={ippure}
              locale={locale}
            >
              {hasIppureDetails && (
                <>
                  {diagnostics.ippure_is_residential !== null && (
                    <TelemetryChip
                      tone={diagnostics.ippure_is_residential ? "pass" : "fail"}
                    >
                      {diagnostics.ippure_is_residential
                        ? s.residentialYes
                        : s.residentialNo}
                    </TelemetryChip>
                  )}
                  {diagnostics.ippure_is_broadcast !== null && (
                    <TelemetryChip
                      tone={diagnostics.ippure_is_broadcast ? "fail" : "neutral"}
                    >
                      {diagnostics.ippure_is_broadcast
                        ? s.broadcastYes
                        : s.broadcastNo}
                    </TelemetryChip>
                  )}
                  {diagnostics.ippure_fraud_score !== null && (
                    <TelemetryChip mono>
                      {locale === "zh"
                        ? copy.fraudScoreZh(diagnostics.ippure_fraud_score)
                        : s.fraudScore(diagnostics.ippure_fraud_score)}
                    </TelemetryChip>
                  )}
                </>
              )}
            </ProviderRow>

            <ProviderRow
              label={s.proxycheck}
              criteriaHint={copy.criteria.proxycheck}
              outcome={proxycheck}
              locale={locale}
            >
              {hasProxycheckDetails && (
                <>
                  {diagnostics.proxycheck_type && (
                    <TelemetryChip
                      tone={
                        proxycheck?.status === "pass" ? "pass" : "neutral"
                      }
                    >
                      {diagnostics.proxycheck_type}
                    </TelemetryChip>
                  )}
                  {diagnostics.proxycheck_risk !== null && (
                    <TelemetryChip
                      mono
                      tone={diagnostics.proxycheck_risk <= 33 ? "neutral" : "fail"}
                    >
                      {s.riskLabel(diagnostics.proxycheck_risk)}
                    </TelemetryChip>
                  )}
                  {diagnostics.proxycheck_proxy && (
                    <TelemetryChip
                      tone={
                        diagnostics.proxycheck_proxy === "yes" ? "fail" : "neutral"
                      }
                    >
                      {diagnostics.proxycheck_proxy === "yes"
                        ? s.proxyYes
                        : s.proxyNo}
                    </TelemetryChip>
                  )}
                  {(diagnostics.proxycheck_devices_address !== null ||
                    diagnostics.proxycheck_devices_subnet !== null) && (
                    <TelemetryChip mono>
                      {s.devicesLabel(
                        diagnostics.proxycheck_devices_address,
                        diagnostics.proxycheck_devices_subnet
                      )}
                    </TelemetryChip>
                  )}
                </>
              )}
            </ProviderRow>

            <ProviderRow
              label={s.scamalytics}
              criteriaHint={copy.criteria.scamalytics}
              outcome={scamalytics}
              locale={locale}
            >
              {hasScamalyticsDetails && diagnostics.scamalytics_score !== null && (
                <>
                  <TelemetryChip mono tone="info">
                    {s.scamalyticsScore(
                      diagnostics.scamalytics_score,
                      diagnostics.scamalytics_risk
                    )}
                  </TelemetryChip>
                  {diagnostics.scamalytics_blacklisted === true && (
                    <TelemetryChip tone="fail">
                      {s.blacklistedBadge}
                    </TelemetryChip>
                  )}
                </>
              )}
            </ProviderRow>

            <ProviderRow
              label={s.rdap}
              criteriaHint={copy.criteria.rdap}
              outcome={rdap}
              locale={locale}
            >
              {hasRdapDetails && diagnostics.rdap_port43 && (
                <TelemetryChip mono tone="info">
                  <GlobeIcon
                    className="size-3 shrink-0 text-status-info"
                    aria-hidden="true"
                  />
                  <span>{s.nativeRir(diagnostics.rdap_port43)}</span>
                </TelemetryChip>
              )}
            </ProviderRow>
          </div>
        </CollapsibleContent>
      </Collapsible>
    </div>
  )
}
