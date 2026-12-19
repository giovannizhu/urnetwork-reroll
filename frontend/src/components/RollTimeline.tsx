import { useState } from "react"
import {
  AlertTriangleIcon,
  CheckCircle2Icon,
  ChevronDownIcon,
  CircleIcon,
  ClockIcon,
  HistoryIcon,
  MinusCircleIcon,
  RefreshCwIcon,
  XCircleIcon,
  XIcon,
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
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Spinner } from "@/components/ui/spinner"
import type {
  ExitReport,
  ProxySummary,
  ScreeningStageName,
  StageStatus,
} from "@/lib/api"
import { dictionaries, translateRollError, type Locale } from "@/lib/i18n"
import { cn } from "@/lib/utils"

export type RollPhase = "creating_proxy" | "warming_up" | "screening" | "done"

export type LiveStageStatus = "pending" | "running" | StageStatus

export interface RollTimelineItem {
  rollNumber: number
  maxRolls: number
  locationLabel: string
  status: "running" | "passed" | "failed"
  phase: RollPhase
  warmupSeconds?: number
  stageStatuses: Partial<Record<ScreeningStageName, LiveStageStatus>>
  liveIp?: string
  proxy?: ProxySummary
  report?: ExitReport
  error?: string
}

export interface RateLimitState {
  rollNumber: number
  secondsRemaining: number
  message: string
}

export type HuntTerminalState =
  | { kind: "exhausted"; rollsAttempted: number; maxRolls: number }
  | { kind: "cancelled"; rollsAttempted: number }
  | null

interface RollTimelineProps {
  locale: Locale
  countryName: string
  maxRolls: number
  rolls: RollTimelineItem[]
  rateLimit: RateLimitState | null
  terminalState: HuntTerminalState
  isHunting: boolean
  canRestart: boolean
  onRestartHunt: () => void
  onDismiss?: () => void
}

type StepVisualStatus =
  | "pending"
  | "running"
  | "done"
  | "pass"
  | "fail"
  | "degraded"
  | "error"
  | "skipped"

interface DetectionStep {
  key: string
  label: string
  status: StepVisualStatus
}

interface FailureTally {
  total: number
  exitDrift: number
  datacenter: number
  upstreamError: number
}

function summarizeFailures(rolls: RollTimelineItem[]): FailureTally {
  let exitDrift = 0
  let datacenter = 0
  let upstreamError = 0

  for (const item of rolls) {
    if (item.status !== "failed") continue
    if (item.report?.exit_drift) {
      exitDrift += 1
    } else if (item.report && !item.report.passed) {
      datacenter += 1
    } else {
      upstreamError += 1
    }
  }

  return {
    total: exitDrift + datacenter + upstreamError,
    exitDrift,
    datacenter,
    upstreamError,
  }
}

function deriveDetectionSteps(
  locale: Locale,
  item: RollTimelineItem
): DetectionStep[] {
  const t = dictionaries[locale].hunt
  const report = item.report
  const stages = report?.stages
  const failedBeforeScreening = Boolean(
    item.error && !report && item.phase === "done"
  )
  const reachedWarmup =
    item.phase === "warming_up" ||
    item.phase === "screening" ||
    item.warmupSeconds !== undefined ||
    Boolean(report)

  let createStatus: StepVisualStatus
  if (item.phase === "creating_proxy") {
    createStatus = "running"
  } else if (failedBeforeScreening && !reachedWarmup) {
    createStatus = "fail"
  } else {
    createStatus = "done"
  }

  let warmupStatus: StepVisualStatus
  if (item.phase === "creating_proxy") {
    warmupStatus = "pending"
  } else if (item.phase === "warming_up") {
    warmupStatus = "running"
  } else if (failedBeforeScreening && !reachedWarmup) {
    warmupStatus = "skipped"
  } else {
    warmupStatus = "done"
  }

  const resolveStageStatus = (name: ScreeningStageName): StepVisualStatus => {
    if (report) {
      const outcome = stages?.[name]
      if (!outcome) return "skipped"
      if (outcome.status === "info") return "done"
      return outcome.status
    }
    if (failedBeforeScreening) {
      return "skipped"
    }
    const live = item.stageStatuses[name]
    if (!live) return "pending"
    if (live === "info") return "done"
    return live
  }

  let diagnosticsStatus: StepVisualStatus
  if (report) {
    const scam = stages?.scamalytics?.status
    const rdap = stages?.rdap?.status
    if (!scam && !rdap) {
      diagnosticsStatus = "skipped"
    } else if (
      scam === "info" ||
      scam === "pass" ||
      rdap === "info" ||
      rdap === "pass"
    ) {
      diagnosticsStatus = "done"
    } else if (scam === "degraded" || rdap === "degraded") {
      diagnosticsStatus = "degraded"
    } else {
      diagnosticsStatus = "error"
    }
  } else if (failedBeforeScreening) {
    diagnosticsStatus = "skipped"
  } else {
    const scam = item.stageStatuses.scamalytics
    const rdap = item.stageStatuses.rdap
    if (scam === "running" || rdap === "running") {
      diagnosticsStatus = "running"
    } else if (
      scam === "info" ||
      scam === "pass" ||
      rdap === "info" ||
      rdap === "pass"
    ) {
      diagnosticsStatus = "done"
    } else if (scam === "error" || rdap === "error") {
      diagnosticsStatus = "error"
    } else {
      diagnosticsStatus = "pending"
    }
  }

  const warmupLabel =
    item.warmupSeconds !== undefined && item.warmupSeconds > 0
      ? t.warmupDurationLabel(Math.round(item.warmupSeconds))
      : t.stepWarmup

  return [
    { key: "create_proxy", label: t.stepCreateProxy, status: createStatus },
    { key: "warmup", label: warmupLabel, status: warmupStatus },
    {
      key: "single_exit",
      label: t.stepSingleExit,
      status: resolveStageStatus("single_exit"),
    },
    {
      key: "ippure",
      label: t.stepIppure,
      status: resolveStageStatus("ippure"),
    },
    {
      key: "proxycheck",
      label: t.stepProxycheck,
      status: resolveStageStatus("proxycheck"),
    },
    {
      key: "diagnostics",
      label: t.stepDiagnostics,
      status: diagnosticsStatus,
    },
  ]
}

function StepStatusIcon({ status }: { status: StepVisualStatus }) {
  switch (status) {
    case "running":
      return <Spinner className="size-3.5 shrink-0 text-status-info" />
    case "done":
    case "pass":
      return (
        <CheckCircle2Icon
          className="size-3.5 shrink-0 text-status-pass"
          aria-hidden="true"
        />
      )
    case "fail":
      return (
        <XCircleIcon
          className="size-3.5 shrink-0 text-status-fail"
          aria-hidden="true"
        />
      )
    case "degraded":
      return (
        <AlertTriangleIcon
          className="size-3.5 shrink-0 text-status-warn"
          aria-hidden="true"
        />
      )
    case "error":
      return (
        <AlertTriangleIcon
          className="size-3.5 shrink-0 text-muted-foreground"
          aria-hidden="true"
        />
      )
    case "skipped":
      return (
        <MinusCircleIcon
          className="size-3.5 shrink-0 text-muted-foreground/70"
          aria-hidden="true"
        />
      )
    case "pending":
    default:
      return (
        <CircleIcon
          className="size-3.5 shrink-0 text-muted-foreground/45"
          aria-hidden="true"
        />
      )
  }
}

function getStepStatusLabel(locale: Locale, status: StepVisualStatus): string {
  const t = dictionaries[locale].hunt
  switch (status) {
    case "running":
      return t.stepStatusRunning
    case "done":
      return t.stepStatusDone
    case "pass":
      return t.stepStatusPass
    case "fail":
      return t.stepStatusFail
    case "degraded":
      return t.stepStatusDegraded
    case "error":
      return t.stepStatusError
    case "skipped":
      return t.stepStatusSkipped
    case "pending":
    default:
      return t.stepStatusPending
  }
}

function getRunningBadgeLabel(locale: Locale, item: RollTimelineItem): string {
  const t = dictionaries[locale].hunt
  if (item.phase === "creating_proxy") return t.phaseCreatingProxy
  if (item.phase === "warming_up") {
    return item.warmupSeconds !== undefined && item.warmupSeconds > 0
      ? t.phaseWarmingUpSeconds(Math.round(item.warmupSeconds))
      : t.phaseWarmingUp
  }
  return t.rollStatusRunning
}

function FailureTallyBadges({
  locale,
  tally,
  testId,
}: {
  locale: Locale
  tally: FailureTally
  testId?: string
}) {
  const t = dictionaries[locale].hunt
  if (tally.total === 0) return null

  return (
    <div
      className="flex flex-wrap items-center gap-1.5"
      aria-label={t.failureTallyLabel}
      data-testid={testId}
    >
      {tally.datacenter > 0 && (
        <Badge
          variant="outline"
          className="border-status-fail-border bg-status-fail-surface text-status-fail-fg tabular-nums"
        >
          {t.failureTallyDatacenter(tally.datacenter)}
        </Badge>
      )}
      {tally.exitDrift > 0 && (
        <Badge
          variant="outline"
          className="border-status-warn-border bg-status-warn-surface text-status-warn-fg tabular-nums"
        >
          {t.failureTallyExitDrift(tally.exitDrift)}
        </Badge>
      )}
      {tally.upstreamError > 0 && (
        <Badge variant="outline" className="text-muted-foreground tabular-nums">
          {t.failureTallyError(tally.upstreamError)}
        </Badge>
      )}
    </div>
  )
}

function HistoryRollRow({
  locale,
  item,
}: {
  locale: Locale
  item: RollTimelineItem
}) {
  const [open, setOpen] = useState(false)
  const t = dictionaries[locale].hunt
  const exitIp = item.report?.ip ?? item.liveIp
  const localizedError = translateRollError(locale, item.error)

  return (
    <div
      className="flex flex-col gap-2.5 rounded-lg border border-border bg-muted/30 p-3.5"
      data-testid={`roll-card-${item.rollNumber}`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm font-semibold text-foreground tabular-nums">
            {t.rollCardTitle(item.rollNumber, item.maxRolls)}
          </span>
          <Badge variant="outline">{item.locationLabel}</Badge>
          {exitIp && (
            <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs text-foreground">
              {exitIp}
            </code>
          )}
        </div>

        <Badge
          variant={
            item.status === "passed"
              ? "outline"
              : item.status === "failed"
                ? "destructive"
                : "secondary"
          }
          className={
            item.status === "passed"
              ? "border-status-pass-border bg-status-pass-surface text-status-pass-fg"
              : undefined
          }
        >
          {item.status === "running" && <Spinner data-icon="inline-start" />}
          {item.status === "passed" && (
            <CheckCircle2Icon data-icon="inline-start" />
          )}
          {item.status === "failed" && <XCircleIcon data-icon="inline-start" />}
          {item.status === "running"
            ? getRunningBadgeLabel(locale, item)
            : item.status === "passed"
              ? t.rollStatusPassed
              : t.rollStatusFailed}
        </Badge>
      </div>

      {item.report?.isp && (
        <p className="text-xs text-muted-foreground">
          {item.report.isp}
          {item.report.asn ? ` (${item.report.asn})` : ""}
        </p>
      )}

      {localizedError && (
        <p className="text-xs text-status-fail-fg">{localizedError}</p>
      )}

      {item.report && (
        <Collapsible open={open} onOpenChange={setOpen}>
          <CollapsibleTrigger asChild>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="min-h-10 w-full justify-between px-2 sm:min-h-7"
            >
              <span className="text-xs">{t.toggleRollDetails}</span>
              <ChevronDownIcon
                data-icon="inline-end"
                className={cn("transition-transform", open && "rotate-180")}
              />
            </Button>
          </CollapsibleTrigger>
          <CollapsibleContent className="pt-2">
            <DiagnosticBadges locale={locale} report={item.report} />
          </CollapsibleContent>
        </Collapsible>
      )}
    </div>
  )
}

function CurrentRollCard({
  locale,
  item,
}: {
  locale: Locale
  item: RollTimelineItem
}) {
  const [detailsOpen, setDetailsOpen] = useState(false)
  const t = dictionaries[locale].hunt
  const steps = deriveDetectionSteps(locale, item)
  const exitIp = item.report?.ip ?? item.liveIp
  const localizedError = translateRollError(locale, item.error)

  return (
    <div data-testid="current-roll-card">
      <div
        className="flex flex-col gap-3.5 border-t border-border pt-4"
        data-testid={`roll-card-${item.rollNumber}`}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-semibold text-foreground tabular-nums">
              {t.rollCardTitle(item.rollNumber, item.maxRolls)}
            </span>
            <Badge variant="outline">{item.locationLabel}</Badge>
            {exitIp && (
              <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs text-foreground">
                {exitIp}
              </code>
            )}
          </div>

          <Badge
            variant={
              item.status === "passed"
                ? "outline"
                : item.status === "failed"
                  ? "destructive"
                  : "secondary"
            }
            className={
              item.status === "passed"
                ? "border-status-pass-border bg-status-pass-surface text-status-pass-fg"
                : undefined
            }
          >
            {item.status === "running" && <Spinner data-icon="inline-start" />}
            {item.status === "passed" && (
              <CheckCircle2Icon data-icon="inline-start" />
            )}
            {item.status === "failed" && (
              <XCircleIcon data-icon="inline-start" />
            )}
            {item.status === "running"
              ? getRunningBadgeLabel(locale, item)
              : item.status === "passed"
                ? t.rollStatusPassed
                : t.rollStatusFailed}
          </Badge>
        </div>

        <div className="flex flex-col gap-2" data-testid="detection-progress">
          <span className="text-xs font-medium text-muted-foreground">
            {t.detectionProgressTitle}
          </span>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {steps.map((step) => (
              <div
                key={step.key}
                data-testid={`detection-step-${step.key}`}
                data-status={step.status}
                className={cn(
                  "flex items-center justify-between gap-2 rounded-md border px-2.5 py-2 text-xs transition-colors",
                  step.status === "running"
                    ? "border-status-info-border bg-status-info-surface/50 text-foreground"
                    : step.status === "fail"
                      ? "border-status-fail-border bg-status-fail-surface/50 text-foreground"
                      : step.status === "degraded"
                        ? "border-status-warn-border bg-status-warn-surface/50 text-foreground"
                        : step.status === "done" || step.status === "pass"
                          ? "border-status-pass-border bg-status-pass-surface/35 text-foreground"
                          : step.status === "skipped" ||
                              step.status === "pending"
                            ? "border-border/70 bg-card/50 text-muted-foreground"
                            : "border-border bg-card text-foreground"
                )}
              >
                <span className="flex min-w-0 items-center gap-2">
                  <StepStatusIcon status={step.status} />
                  <span className="truncate font-medium">{step.label}</span>
                </span>
                <span
                  className={cn(
                    "shrink-0 text-xs",
                    step.status === "fail"
                      ? "font-medium text-status-fail-fg"
                      : step.status === "done" || step.status === "pass"
                        ? "text-status-pass-fg"
                        : step.status === "degraded"
                          ? "text-status-warn-fg"
                          : step.status === "running"
                            ? "font-medium text-status-info-fg"
                            : "text-muted-foreground"
                  )}
                >
                  {getStepStatusLabel(locale, step.status)}
                </span>
              </div>
            ))}
          </div>
        </div>

        {localizedError && (
          <p className="text-xs text-status-fail-fg">{localizedError}</p>
        )}

        {item.report && (
          <Collapsible open={detailsOpen} onOpenChange={setDetailsOpen}>
            <CollapsibleTrigger asChild>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="min-h-10 w-full justify-between px-2 sm:min-h-7"
              >
                <span className="truncate text-xs">
                  {t.toggleRollDetails}
                  {item.report.isp ? ` · ${item.report.isp}` : ""}
                </span>
                <ChevronDownIcon
                  data-icon="inline-end"
                  className={cn(
                    "shrink-0 transition-transform",
                    detailsOpen && "rotate-180"
                  )}
                />
              </Button>
            </CollapsibleTrigger>
            <CollapsibleContent className="pt-2">
              <DiagnosticBadges locale={locale} report={item.report} />
            </CollapsibleContent>
          </Collapsible>
        )}
      </div>
    </div>
  )
}

export function RollTimeline({
  locale,
  countryName,
  maxRolls,
  rolls,
  rateLimit,
  terminalState,
  isHunting,
  canRestart,
  onRestartHunt,
  onDismiss,
}: RollTimelineProps) {
  const [historyOpen, setHistoryOpen] = useState(false)
  const t = dictionaries[locale].hunt

  if (rolls.length === 0 && !rateLimit && !terminalState && !isHunting) {
    return null
  }

  const currentRoll = rolls.length > 0 ? rolls[rolls.length - 1] : null
  const historyRolls = rolls.length > 1 ? rolls.slice(0, -1) : []
  const reversedHistory = [...historyRolls].reverse()
  const effectiveMaxRolls = Math.max(1, currentRoll?.maxRolls ?? maxRolls)
  const currentRollNumber = currentRoll?.rollNumber ?? 0
  const progressPct = Math.min(
    100,
    Math.round((currentRollNumber / effectiveMaxRolls) * 100)
  )
  const previousFailedCount = historyRolls.filter(
    (item) => item.status === "failed"
  ).length
  const failureTally = summarizeFailures(rolls)
  const dialogOpen = historyOpen && historyRolls.length > 0

  // Meaningful polite announcement for screen readers (excludes 1s countdown ticks).
  let liveAnnouncement = ""
  if (terminalState?.kind === "exhausted") {
    liveAnnouncement = t.exhaustedTitle
  } else if (terminalState?.kind === "cancelled") {
    liveAnnouncement = t.cancelledNotice(terminalState.rollsAttempted)
  } else if (currentRoll) {
    if (currentRoll.status === "running") {
      liveAnnouncement = t.liveAnnouncementPhase(
        currentRoll.rollNumber,
        getRunningBadgeLabel(locale, currentRoll)
      )
    } else {
      liveAnnouncement = t.liveAnnouncementRollResult(
        currentRoll.rollNumber,
        currentRoll.status === "passed"
      )
    }
  }

  const exhaustedAdvice =
    failureTally.exitDrift > 0 &&
    failureTally.exitDrift >= failureTally.datacenter
      ? t.exhaustedAdviceDrift
      : failureTally.datacenter > 0
        ? t.exhaustedAdviceDatacenter
        : null

  return (
    <>
      <Card data-testid="roll-timeline">
        <div
          className="sr-only"
          role="status"
          aria-live="polite"
          aria-atomic="true"
        >
          {liveAnnouncement}
        </div>

        <CardHeader>
          <CardTitle>{t.timelineTitle}</CardTitle>
          <CardDescription className="tabular-nums">
            {currentRoll
              ? t.timelineActiveSubtitle(
                  countryName,
                  currentRoll.rollNumber,
                  effectiveMaxRolls
                )
              : t.timelineSubtitle(countryName, effectiveMaxRolls)}
          </CardDescription>
          <CardAction className="flex items-center gap-1.5">
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="min-h-10 tabular-nums sm:min-h-7"
              disabled={historyRolls.length === 0}
              onClick={() => setHistoryOpen(true)}
              data-testid="roll-history-trigger"
            >
              <HistoryIcon data-icon="inline-start" />
              {t.historyButton(historyRolls.length)}
            </Button>

            {!isHunting && onDismiss && (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="min-h-10 sm:min-h-7"
                onClick={onDismiss}
                aria-label={t.dismissTimeline}
                data-testid="dismiss-timeline-button"
              >
                <XIcon data-icon="inline-start" />
                <span className="hidden sm:inline">{t.dismissTimeline}</span>
              </Button>
            )}
          </CardAction>
        </CardHeader>

        <CardContent className="flex flex-col gap-4">
          <div className="flex flex-col gap-2">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <span className="font-medium text-foreground tabular-nums">
                {t.progressLabel(currentRollNumber, effectiveMaxRolls)}
              </span>
              <div className="flex flex-wrap items-center gap-2">
                {previousFailedCount > 0 && (
                  <span className="text-muted-foreground tabular-nums">
                    {t.previousFailedSummary(previousFailedCount)}
                  </span>
                )}
                <FailureTallyBadges
                  locale={locale}
                  tally={failureTally}
                  testId="live-failure-tally"
                />
              </div>
            </div>
            <div
              role="progressbar"
              aria-label={t.timelineTitle}
              aria-valuemin={0}
              aria-valuenow={currentRollNumber}
              aria-valuemax={effectiveMaxRolls}
              className="h-2 w-full overflow-hidden rounded-full bg-muted"
            >
              <div
                className="h-full rounded-full bg-primary transition-[width] duration-300"
                style={{ width: `${progressPct}%` }}
              />
            </div>
          </div>

          {rateLimit && (
            <Alert
              role="status"
              className="border-status-warn-border bg-status-warn-surface/50 text-status-warn-fg"
              data-testid="rate-limit-banner"
            >
              <ClockIcon className="text-status-warn" />
              <AlertTitle>{t.rateLimitTitle}</AlertTitle>
              <AlertDescription className="text-status-warn-fg/90 tabular-nums">
                {t.rateLimitBanner(
                  rateLimit.rollNumber,
                  rateLimit.secondsRemaining
                )}
              </AlertDescription>
            </Alert>
          )}

          {terminalState?.kind === "exhausted" && (
            <Alert variant="destructive" data-testid="hunt-exhausted-alert">
              <AlertTriangleIcon />
              <AlertTitle>{t.exhaustedTitle}</AlertTitle>
              <AlertDescription className="flex flex-col gap-3">
                <span className="tabular-nums">
                  {t.exhaustedBody(
                    terminalState.rollsAttempted,
                    terminalState.maxRolls
                  )}
                </span>
                {failureTally.total > 0 && (
                  <div className="flex flex-col gap-1.5">
                    <FailureTallyBadges
                      locale={locale}
                      tally={failureTally}
                      testId="exhausted-failure-tally"
                    />
                    {exhaustedAdvice && (
                      <p className="text-xs text-foreground/85">
                        {exhaustedAdvice}
                      </p>
                    )}
                  </div>
                )}
                {canRestart && (
                  <div>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      className="min-h-10 sm:min-h-8"
                      onClick={onRestartHunt}
                    >
                      <RefreshCwIcon data-icon="inline-start" />
                      {t.rollAgain}
                    </Button>
                  </div>
                )}
              </AlertDescription>
            </Alert>
          )}

          {terminalState?.kind === "cancelled" && (
            <Alert role="status" data-testid="hunt-cancelled-alert">
              <AlertTriangleIcon className="text-status-warn" />
              <AlertTitle>{t.cancelledTitle}</AlertTitle>
              <AlertDescription className="flex flex-col gap-3">
                <span className="tabular-nums">
                  {t.cancelledNotice(terminalState.rollsAttempted)}
                </span>
                {canRestart && (
                  <div>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      className="min-h-10 sm:min-h-8"
                      onClick={onRestartHunt}
                      data-testid="cancelled-roll-again-button"
                    >
                      <RefreshCwIcon data-icon="inline-start" />
                      {t.rollAgain}
                    </Button>
                  </div>
                )}
              </AlertDescription>
            </Alert>
          )}

          {currentRoll && (
            <CurrentRollCard
              key={currentRoll.rollNumber}
              locale={locale}
              item={currentRoll}
            />
          )}
        </CardContent>
      </Card>

      <Dialog open={dialogOpen} onOpenChange={setHistoryOpen}>
        <DialogContent
          className="sm:max-w-2xl"
          data-testid="roll-history-dialog"
        >
          <DialogHeader>
            <DialogTitle>{t.historyDialogTitle}</DialogTitle>
            <DialogDescription className="tabular-nums">
              {t.historyDialogDescription(historyRolls.length)}
            </DialogDescription>
          </DialogHeader>

          <div className="flex max-h-[70vh] flex-col gap-3 overflow-y-auto pr-1">
            {reversedHistory.length === 0 ? (
              <p className="py-4 text-center text-xs text-muted-foreground">
                {t.historyEmpty}
              </p>
            ) : (
              reversedHistory.map((item) => (
                <HistoryRollRow
                  key={item.rollNumber}
                  locale={locale}
                  item={item}
                />
              ))
            )}
          </div>
        </DialogContent>
      </Dialog>
    </>
  )
}
