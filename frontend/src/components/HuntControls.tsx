import { useEffect, useMemo, useRef, useState } from "react"
import {
  ActivityIcon,
  AlertTriangleIcon,
  ChevronsUpDownIcon,
  GlobeIcon,
  PlayIcon,
  ShieldAlertIcon,
  ShieldCheckIcon,
  SquareIcon,
} from "lucide-react"

import { Alert, AlertDescription } from "@/components/ui/alert"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command"
import {
  Field,
  FieldContent,
  FieldDescription,
  FieldGroup,
  FieldLabel,
} from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { Spinner } from "@/components/ui/spinner"
import type {
  ExitReport,
  LocationOption,
  ProxySummary,
  ServerLimits,
} from "@/lib/api"
import { dictionaries, translateErrorCode, type Locale } from "@/lib/i18n"
import { cn } from "@/lib/utils"

interface HuntControlsProps {
  locale: Locale
  countries: LocationOption[]
  isLoadingCountries: boolean
  countryCode: string
  onCountryChange: (code: string) => void
  maxRolls: number
  onMaxRollsChange: (value: number) => void
  revokeOnSuccess: boolean
  onRevokeOnSuccessChange: (checked: boolean) => void
  limits: ServerLimits
  proxyCount: number
  existingProxy?: ProxySummary | null
  checkReport?: ExitReport | null
  isCheckingProxy?: boolean
  onCheckCurrentProxy?: () => Promise<void>
  proMultiProxyBlocked: boolean
  isHunting: boolean
  isCancelling: boolean
  confirmDialogOpen: boolean
  onConfirmDialogOpenChange: (open: boolean) => void
  huntErrorCode: string | null
  onRequestStartHunt: () => void
  onConfirmReplaceAndStart: () => void
  onCancelHunt: () => Promise<void>
}

export function HuntControls({
  locale,
  countries,
  isLoadingCountries,
  countryCode,
  onCountryChange,
  maxRolls,
  onMaxRollsChange,
  revokeOnSuccess,
  onRevokeOnSuccessChange,
  limits,
  proxyCount,
  existingProxy = null,
  checkReport = null,
  isCheckingProxy = false,
  onCheckCurrentProxy,
  proMultiProxyBlocked,
  isHunting,
  isCancelling,
  confirmDialogOpen,
  onConfirmDialogOpenChange,
  huntErrorCode,
  onRequestStartHunt,
  onConfirmReplaceAndStart,
  onCancelHunt,
}: HuntControlsProps) {
  const [countryOpen, setCountryOpen] = useState(false)
  const [maxRollsDraft, setMaxRollsDraft] = useState(() => String(maxRolls))
  const prevMaxRollsPropRef = useRef(maxRolls)
  const t = dictionaries[locale].hunt
  const s = dictionaries[locale].screening

  useEffect(() => {
    if (prevMaxRollsPropRef.current !== maxRolls) {
      prevMaxRollsPropRef.current = maxRolls
      setMaxRollsDraft(String(maxRolls))
    }
  }, [maxRolls])

  const selectedCountry = countries.find(
    (item) => item.country_code.toUpperCase() === countryCode.toUpperCase()
  )
  const hardLimit = Math.max(1, limits.max_rolls_hard_limit)
  const effectiveDefault = Math.min(
    Math.max(1, limits.max_rolls_default),
    hardLimit
  )
  const blocked = proMultiProxyBlocked || proxyCount > 1

  const parsedDraft = /^\d+$/.test(maxRollsDraft.trim())
    ? Number.parseInt(maxRollsDraft.trim(), 10)
    : Number.NaN
  const invalidMaxRolls =
    !Number.isFinite(parsedDraft) ||
    parsedDraft < 1 ||
    parsedDraft > hardLimit

  const canStart =
    !blocked &&
    !isHunting &&
    !isLoadingCountries &&
    Boolean(countryCode) &&
    !invalidMaxRolls

  const presets = useMemo(() => {
    const raw = [5, 15, 30]
      .map((n) => Math.min(n, hardLimit))
      .filter((n) => n >= 1)
    if (hardLimit < 5 && !raw.includes(1)) {
      raw.unshift(1)
    }
    return Array.from(new Set(raw)).sort((a, b) => a - b)
  }, [hardLimit])

  // Keyboard shortcuts: Cmd/Ctrl+Enter to start when ready, Esc to cancel active hunt when no modal is open.
  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented) return
      const hasOpenModal = Boolean(
        document.querySelector('[role="dialog"], [role="alertdialog"]')
      )

      if (
        (event.metaKey || event.ctrlKey) &&
        event.key === "Enter" &&
        canStart &&
        !confirmDialogOpen &&
        !countryOpen &&
        !hasOpenModal
      ) {
        event.preventDefault()
        onRequestStartHunt()
        return
      }

      if (
        event.key === "Escape" &&
        isHunting &&
        !isCancelling &&
        !confirmDialogOpen &&
        !countryOpen &&
        !hasOpenModal
      ) {
        event.preventDefault()
        void onCancelHunt()
      }
    }

    window.addEventListener("keydown", handleKeyDown)
    return () => {
      window.removeEventListener("keydown", handleKeyDown)
    }
  }, [
    canStart,
    confirmDialogOpen,
    countryOpen,
    isCancelling,
    isHunting,
    onCancelHunt,
    onRequestStartHunt,
  ])

  function handleMaxRollsInput(raw: string) {
    setMaxRollsDraft(raw)
    const trimmed = raw.trim()
    if (!/^\d+$/.test(trimmed)) return
    const parsed = Number.parseInt(trimmed, 10)
    if (parsed >= 1 && parsed <= hardLimit) {
      prevMaxRollsPropRef.current = parsed
      onMaxRollsChange(parsed)
    }
  }

  function handlePresetSelect(preset: number) {
    setMaxRollsDraft(String(preset))
    prevMaxRollsPropRef.current = preset
    onMaxRollsChange(preset)
  }

  const selectedCountryLabel = selectedCountry
    ? `${selectedCountry.name} (${selectedCountry.country_code})`
    : countryCode || t.unknownCountryFallback

  return (
    <>
      {isHunting ? (
        <section
          aria-label={t.hunting}
          data-testid="active-hunt-bar"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-status-info-border bg-status-info-surface/40 px-4 py-3 text-card-foreground"
        >
          <div className="flex min-w-0 flex-1 items-center gap-2.5">
            <Spinner className="size-4 shrink-0 text-status-info" />
            <div className="flex min-w-0 flex-col">
              <span className="truncate text-sm font-semibold text-foreground tabular-nums">
                {t.activeHuntBarSummary(selectedCountryLabel, maxRolls)}
              </span>
              {huntErrorCode && (
                <span
                  className="text-xs text-destructive"
                  data-testid="hunt-error-alert"
                >
                  {translateErrorCode(locale, huntErrorCode)}
                </span>
              )}
            </div>
          </div>

          <Button
            type="button"
            variant="destructive"
            size="sm"
            className="min-h-10 shrink-0 sm:min-h-8"
            disabled={isCancelling}
            onClick={() => void onCancelHunt()}
            data-testid="cancel-hunt-button"
          >
            {isCancelling ? (
              <Spinner data-icon="inline-start" />
            ) : (
              <SquareIcon data-icon="inline-start" />
            )}
            <span>{isCancelling ? t.cancelling : t.cancelHunt}</span>
            <kbd className="ml-1 hidden rounded border border-current/35 px-1.5 py-0.5 font-mono text-xs leading-none opacity-95 sm:inline-flex">
              {t.shortcutCancelHint}
            </kbd>
          </Button>
        </section>
      ) : (
        <Card>
          <CardHeader>
            <CardTitle>{t.controlsTitle}</CardTitle>
            <CardDescription>{t.controlsDescription}</CardDescription>
          </CardHeader>

          <CardContent className="flex flex-col gap-4">
            {blocked && (
              <Alert variant="destructive">
                <ShieldAlertIcon />
                <AlertDescription>{t.proBlockedHint}</AlertDescription>
              </Alert>
            )}

            {huntErrorCode && (
              <Alert variant="destructive" data-testid="hunt-error-alert">
                <ShieldAlertIcon />
                <AlertDescription>
                  {translateErrorCode(locale, huntErrorCode)}
                </AlertDescription>
              </Alert>
            )}

            <FieldGroup>
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                <Field className="sm:col-span-2">
                  <FieldLabel htmlFor="hunt-country-trigger">
                    {t.countryLabel}
                  </FieldLabel>
                  <Popover open={countryOpen} onOpenChange={setCountryOpen}>
                    <PopoverTrigger asChild>
                      <Button
                        id="hunt-country-trigger"
                        type="button"
                        variant="outline"
                        role="combobox"
                        aria-expanded={countryOpen}
                        disabled={blocked || isHunting || isLoadingCountries}
                        className="min-h-11 w-full justify-between font-normal sm:min-h-9"
                        data-testid="country-combobox"
                      >
                        <span className="flex min-w-0 items-center gap-2">
                          <GlobeIcon className="size-4 shrink-0 text-muted-foreground" />
                          {isLoadingCountries ? (
                            <span className="truncate text-muted-foreground">
                              {t.countryLoading}
                            </span>
                          ) : selectedCountry ? (
                            <span className="flex min-w-0 items-center gap-1.5">
                              <span className="truncate">
                                {selectedCountry.name} (
                                {selectedCountry.country_code})
                              </span>
                              {selectedCountry.stable && (
                                <Badge
                                  variant="outline"
                                  className="shrink-0 border-status-pass-border bg-status-pass-surface text-status-pass-fg"
                                >
                                  {t.stablePoolBadge}
                                </Badge>
                              )}
                            </span>
                          ) : (
                            <span className="truncate text-muted-foreground">
                              {countryCode || t.countryPlaceholder}
                            </span>
                          )}
                        </span>
                        <ChevronsUpDownIcon className="size-4 shrink-0 opacity-50" />
                      </Button>
                    </PopoverTrigger>
                    <PopoverContent
                      className="w-(--radix-popover-trigger-width) max-w-[calc(100vw-2rem)] p-0"
                      align="start"
                    >
                      <Command>
                        <CommandInput
                          placeholder={t.countrySearchPlaceholder}
                        />
                        <CommandList>
                          <CommandEmpty>{t.countryEmpty}</CommandEmpty>
                          <CommandGroup>
                            {countries.map((item) => {
                              const isSelected =
                                item.country_code.toUpperCase() ===
                                countryCode.toUpperCase()
                              return (
                                <CommandItem
                                  key={item.location_id}
                                  value={`${item.name} ${item.country_code}`}
                                  data-checked={isSelected}
                                  onSelect={() => {
                                    onCountryChange(item.country_code)
                                    setCountryOpen(false)
                                  }}
                                >
                                  <span className="truncate font-medium">
                                    {item.name}
                                  </span>
                                  <Badge variant="outline" className="ml-1">
                                    {item.country_code}
                                  </Badge>
                                  {item.stable && (
                                    <Badge
                                      variant="outline"
                                      className="border-status-pass-border bg-status-pass-surface text-status-pass-fg"
                                    >
                                      {t.stablePoolBadge}
                                    </Badge>
                                  )}
                                  <span className="ml-auto shrink-0 text-xs text-muted-foreground tabular-nums">
                                    {t.providerCount(item.provider_count)}
                                  </span>
                                </CommandItem>
                              )
                            })}
                          </CommandGroup>
                        </CommandList>
                      </Command>
                    </PopoverContent>
                  </Popover>
                </Field>

                <Field data-invalid={invalidMaxRolls ? "true" : undefined}>
                  <FieldLabel htmlFor="hunt-max-rolls">
                    {t.maxRollsLabel}
                  </FieldLabel>
                  <Input
                    id="hunt-max-rolls"
                    type="number"
                    inputMode="numeric"
                    min={1}
                    max={hardLimit}
                    value={maxRollsDraft}
                    onChange={(e) => handleMaxRollsInput(e.target.value)}
                    disabled={blocked || isHunting}
                    aria-invalid={invalidMaxRolls || undefined}
                    aria-describedby="hunt-max-rolls-hint"
                    className="min-h-11 text-base tabular-nums sm:min-h-9 sm:text-sm"
                  />
                  {presets.length > 1 && (
                    <div
                      className="flex flex-wrap items-center gap-1.5 pt-0.5"
                      role="group"
                      aria-label={t.maxRollsPresetsLabel}
                    >
                      {presets.map((preset) => {
                        const active = !invalidMaxRolls && parsedDraft === preset
                        return (
                          <Button
                            key={preset}
                            type="button"
                            size="xs"
                            variant={active ? "secondary" : "outline"}
                            aria-pressed={active}
                            disabled={blocked || isHunting}
                            className="min-h-10 min-w-11 tabular-nums sm:min-h-6 sm:min-w-9"
                            onClick={() => handlePresetSelect(preset)}
                          >
                            {preset}
                          </Button>
                        )
                      })}
                    </div>
                  )}
                  <FieldDescription
                    id="hunt-max-rolls-hint"
                    className={cn(
                      "tabular-nums text-pretty",
                      invalidMaxRolls && "text-destructive"
                    )}
                  >
                    {invalidMaxRolls
                      ? t.maxRollsOutOfRange(hardLimit)
                      : t.maxRollsCapHint(effectiveDefault, hardLimit)}
                  </FieldDescription>
                </Field>
              </div>

              <Field orientation="horizontal">
                <Checkbox
                  id="hunt-revoke-on-success"
                  checked={revokeOnSuccess}
                  onCheckedChange={(checked) =>
                    onRevokeOnSuccessChange(checked === true)
                  }
                  disabled={blocked || isHunting}
                />
                <FieldContent>
                  <FieldLabel htmlFor="hunt-revoke-on-success">
                    {t.revokeOnSuccessLabel}
                  </FieldLabel>
                  <FieldDescription className="text-pretty">
                    {t.revokeOnSuccessDesc}
                  </FieldDescription>
                </FieldContent>
              </Field>
            </FieldGroup>

            <div className="flex flex-wrap items-center gap-2 pt-1">
              <Button
                type="button"
                className="min-h-11 w-full sm:min-h-9 sm:w-auto"
                disabled={!canStart}
                onClick={onRequestStartHunt}
                data-testid="start-hunt-button"
              >
                <PlayIcon data-icon="inline-start" />
                <span>{t.startHunt}</span>
                <kbd className="ml-1 hidden rounded border border-primary-foreground/35 px-1.5 py-0.5 font-mono text-xs leading-none opacity-95 sm:inline-flex">
                  {t.shortcutStartHint}
                </kbd>
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      <AlertDialog
        open={confirmDialogOpen}
        onOpenChange={onConfirmDialogOpenChange}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t.confirmReplaceTitle}</AlertDialogTitle>
            <AlertDialogDescription>
              {t.confirmReplaceBody}
            </AlertDialogDescription>
          </AlertDialogHeader>

          {checkReport ? (
            <div className="flex flex-col gap-2.5">
              <div className="flex flex-col gap-1.5 rounded-lg border border-border bg-muted/40 p-3 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-medium text-muted-foreground">
                    {t.confirmReplaceCurrentExit}
                  </span>
                  <Badge
                    variant={checkReport.passed ? "outline" : "destructive"}
                    className={
                      checkReport.passed
                        ? "border-status-pass-border bg-status-pass-surface text-status-pass-fg"
                        : undefined
                    }
                  >
                    {checkReport.passed ? (
                      <ShieldCheckIcon data-icon="inline-start" />
                    ) : (
                      <AlertTriangleIcon data-icon="inline-start" />
                    )}
                    {checkReport.passed
                      ? s.residentialBadge
                      : checkReport.exit_drift
                        ? s.exitDriftBadge
                        : s.nonResidentialBadge}
                  </Badge>
                </div>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-foreground">
                  {checkReport.ip && (
                    <code className="font-mono font-medium">
                      {checkReport.ip}
                    </code>
                  )}
                  {checkReport.isp && (
                    <span className="text-muted-foreground">
                      {checkReport.isp}
                      {checkReport.asn ? ` (${checkReport.asn})` : ""}
                    </span>
                  )}
                </div>
              </div>

              {checkReport.passed && (
                <div
                  role="status"
                  className="flex items-start gap-2 rounded-lg border border-status-warn-border bg-status-warn-surface p-3 text-xs text-status-warn-fg"
                  data-testid="confirm-replace-residential-warning"
                >
                  <AlertTriangleIcon
                    className="mt-0.5 size-4 shrink-0 text-status-warn"
                    aria-hidden="true"
                  />
                  <span>{t.confirmReplaceAlreadyResidentialWarning}</span>
                </div>
              )}
            </div>
          ) : (
            <div className="flex flex-col gap-2.5 rounded-lg border border-border bg-muted/35 p-3 text-xs text-muted-foreground">
              {existingProxy?.description && (
                <span className="font-medium text-foreground">
                  {existingProxy.description}
                </span>
              )}
              <p>{t.confirmReplaceUncheckedHint}</p>
              {onCheckCurrentProxy && (
                <div>
                  <Button
                    type="button"
                    variant="secondary"
                    size="sm"
                    className="min-h-10 sm:min-h-8"
                    disabled={isCheckingProxy}
                    onClick={() => {
                      onConfirmDialogOpenChange(false)
                      void onCheckCurrentProxy()
                    }}
                    data-testid="confirm-replace-check-first"
                  >
                    {isCheckingProxy ? (
                      <Spinner data-icon="inline-start" />
                    ) : (
                      <ActivityIcon data-icon="inline-start" />
                    )}
                    {t.confirmReplaceCheckFirst}
                  </Button>
                </div>
              )}
            </div>
          )}

          <AlertDialogFooter>
            <AlertDialogCancel className="min-h-10 sm:min-h-8">
              {t.confirmReplaceCancel}
            </AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              className="min-h-10 sm:min-h-8"
              onClick={onConfirmReplaceAndStart}
              data-testid="confirm-replace-action"
            >
              {t.confirmReplaceAction}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}
