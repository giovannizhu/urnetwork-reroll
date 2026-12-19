import { useEffect, useRef, useState } from "react"

import { ExistingProxyPanel } from "@/components/ExistingProxyPanel"
import { Footer } from "@/components/Footer"
import { Header } from "@/components/Header"
import { HuntControls } from "@/components/HuntControls"
import {
  RollTimeline,
  type HuntTerminalState,
  type RateLimitState,
  type RollTimelineItem,
} from "@/components/RollTimeline"
import { SessionCard } from "@/components/SessionCard"
import { Card, CardContent, CardHeader } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import {
  ApiError,
  cancelActiveHunt,
  checkCurrentProxy,
  connectWithAuthCode,
  fetchCurrentSession,
  fetchLocations,
  revokeCurrentSession,
  sendUnloadRevokeBeacon,
  streamHunt,
  type ExitReport,
  type HuntSseEvent,
  type HuntSucceededPayload,
  type LocationOption,
  type ServerLimits,
  type SessionOverviewResponse,
} from "@/lib/api"
import {
  detectInitialLocale,
  dictionaries,
  persistLocale,
  type Locale,
} from "@/lib/i18n"
import {
  applyThemeToDocument,
  detectInitialTheme,
  persistTheme,
  subscribeSystemThemeChange,
  type ThemePreference,
} from "@/lib/theme"

const HUNT_PREFS_STORAGE_KEY = "urnetwork_reroll_hunt_prefs"

interface SavedHuntPrefs {
  countryCode?: string
  maxRolls?: number
  revokeOnSuccess?: boolean
}

function loadSavedHuntPrefs(): SavedHuntPrefs {
  if (typeof window === "undefined") return {}
  try {
    const raw = window.localStorage.getItem(HUNT_PREFS_STORAGE_KEY)
    if (!raw) return {}
    const parsed = JSON.parse(raw) as unknown
    if (!parsed || typeof parsed !== "object") return {}
    const record = parsed as Record<string, unknown>
    return {
      countryCode:
        typeof record.countryCode === "string" && record.countryCode.trim()
          ? record.countryCode.trim().toUpperCase()
          : undefined,
      maxRolls:
        typeof record.maxRolls === "number" &&
        Number.isInteger(record.maxRolls) &&
        record.maxRolls >= 1
          ? record.maxRolls
          : undefined,
      revokeOnSuccess:
        typeof record.revokeOnSuccess === "boolean"
          ? record.revokeOnSuccess
          : undefined,
    }
  } catch {
    return {}
  }
}

function persistHuntPrefs(prefs: SavedHuntPrefs): void {
  if (typeof window === "undefined") return
  try {
    window.localStorage.setItem(HUNT_PREFS_STORAGE_KEY, JSON.stringify(prefs))
  } catch {
    // Ignore storage errors in restricted contexts.
  }
}

const DEFAULT_OVERVIEW: SessionOverviewResponse = {
  connected: false,
  proxy_count: 0,
  proxies: [],
  pro_multi_proxy_blocked: false,
  limits: {
    max_rolls_default: 15,
    max_rolls_hard_limit: 30,
    session_idle_timeout_seconds: 900,
    max_concurrent_hunts_per_ip: 1,
    max_concurrent_hunts_global: 10,
  },
}

function clampMaxRolls(value: number, limits: ServerLimits): number {
  const hardLimit = Math.max(1, limits.max_rolls_hard_limit)
  const fallback = Math.min(Math.max(1, limits.max_rolls_default), hardLimit)
  if (!Number.isFinite(value) || value < 1) {
    return fallback
  }
  return Math.min(value, hardLimit)
}

export function App() {
  const [initialPrefs] = useState<SavedHuntPrefs>(() => loadSavedHuntPrefs())

  const [locale, setLocale] = useState<Locale>(() => detectInitialLocale())
  const [theme, setTheme] = useState<ThemePreference>(() =>
    detectInitialTheme()
  )
  const [overview, setOverview] =
    useState<SessionOverviewResponse>(DEFAULT_OVERVIEW)
  const [isInitialLoading, setIsInitialLoading] = useState(true)
  const [isConnecting, setIsConnecting] = useState(false)
  const [isDisconnecting, setIsDisconnecting] = useState(false)
  const [isCheckingProxy, setIsCheckingProxy] = useState(false)
  const [checkReport, setCheckReport] = useState<ExitReport | null>(null)
  const [checkErrorCode, setCheckErrorCode] = useState<string | null>(null)
  const [errorCode, setErrorCode] = useState<string | null>(null)
  const [statusNotice, setStatusNotice] = useState<string | null>(null)

  // Locations & Hunt controls state (restored from localStorage when available)
  const [countries, setCountries] = useState<LocationOption[]>([])
  const [isLoadingCountries, setIsLoadingCountries] = useState(true)
  const [countryCode, setCountryCode] = useState(
    initialPrefs.countryCode ?? "US"
  )
  const [maxRolls, setMaxRolls] = useState(initialPrefs.maxRolls ?? 15)
  const [revokeOnSuccess, setRevokeOnSuccess] = useState(
    initialPrefs.revokeOnSuccess ?? false
  )
  const [confirmDialogOpen, setConfirmDialogOpen] = useState(false)

  // Live Hunt SSE state
  const [isHunting, setIsHunting] = useState(false)
  const [isCancelling, setIsCancelling] = useState(false)
  const [huntErrorCode, setHuntErrorCode] = useState<string | null>(null)
  const [rolls, setRolls] = useState<RollTimelineItem[]>([])
  const [activeHuntMeta, setActiveHuntMeta] = useState<{
    countryName: string | null
    maxRolls: number
  }>({ countryName: null, maxRolls: initialPrefs.maxRolls ?? 15 })
  const [rateLimit, setRateLimit] = useState<RateLimitState | null>(null)
  const [huntTerminalState, setHuntTerminalState] =
    useState<HuntTerminalState>(null)
  const [huntResult, setHuntResult] = useState<HuntSucceededPayload | null>(
    null
  )

  const huntAbortRef = useRef<AbortController | null>(null)
  const timelineSectionRef = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    persistLocale(locale)
    document.documentElement.lang = locale === "zh" ? "zh-CN" : "en"
    document.title = dictionaries[locale].app.title
  }, [locale])

  useEffect(() => {
    persistTheme(theme)
    applyThemeToDocument(theme)
    if (theme !== "system") return
    return subscribeSystemThemeChange(() => {
      applyThemeToDocument("system")
    })
  }, [theme])

  useEffect(() => {
    if (isInitialLoading) return
    persistHuntPrefs({
      countryCode,
      maxRolls,
      revokeOnSuccess,
    })
  }, [countryCode, isInitialLoading, maxRolls, revokeOnSuccess])

  useEffect(() => {
    let active = true
    async function loadInitialData() {
      const [sessionRes, locationsRes] = await Promise.allSettled([
        fetchCurrentSession(),
        fetchLocations(),
      ])

      if (!active) return

      let resolvedLimits: ServerLimits = DEFAULT_OVERVIEW.limits

      if (sessionRes.status === "fulfilled") {
        resolvedLimits = sessionRes.value.limits
        setOverview(sessionRes.value)
      } else {
        const err = sessionRes.reason
        setErrorCode(err instanceof ApiError ? err.errorCode : "NETWORK_ERROR")
      }

      if (locationsRes.status === "fulfilled") {
        resolvedLimits = locationsRes.value.limits
        const loadedCountries = locationsRes.value.countries
        setCountries(loadedCountries)

        const savedCode = initialPrefs.countryCode
        const hasSavedCode =
          Boolean(savedCode) &&
          loadedCountries.some(
            (c) => c.country_code.toUpperCase() === savedCode?.toUpperCase()
          )
        const resolvedCode = hasSavedCode
          ? (savedCode as string)
          : locationsRes.value.default_country_code || "US"
        setCountryCode(resolvedCode)
      }

      setOverview((prev) => ({
        ...prev,
        limits: resolvedLimits,
      }))
      const preferredRolls =
        initialPrefs.maxRolls ?? resolvedLimits.max_rolls_default
      setMaxRolls(clampMaxRolls(preferredRolls, resolvedLimits))

      setIsLoadingCountries(false)
      setIsInitialLoading(false)
    }
    void loadInitialData()
    return () => {
      active = false
    }
  }, [initialPrefs])

  // Live 1-second countdown during URnetwork rate-limit pauses.
  const hasActiveRateLimit = rateLimit !== null
  useEffect(() => {
    if (!hasActiveRateLimit) return
    const timer = window.setInterval(() => {
      setRateLimit((prev) => {
        if (!prev) return null
        if (prev.secondsRemaining <= 1) {
          return { ...prev, secondsRemaining: 0 }
        }
        return { ...prev, secondsRemaining: prev.secondsRemaining - 1 }
      })
    }, 1000)
    return () => {
      window.clearInterval(timer)
    }
  }, [hasActiveRateLimit])

  // Revoke Session automatically when closing the tab while connected.
  // Uses ?reason=unload grace window so page refreshes stay connected.
  useEffect(() => {
    if (!overview.connected) return

    let sent = false
    const handlePageHide = () => {
      if (sent) return
      sent = true
      sendUnloadRevokeBeacon()
    }

    window.addEventListener("pagehide", handlePageHide)
    return () => {
      window.removeEventListener("pagehide", handlePageHide)
    }
  }, [overview.connected])

  // Ensure abort on unmount.
  useEffect(() => {
    return () => {
      huntAbortRef.current?.abort()
    }
  }, [])

  async function ensureLocationsLoaded() {
    if (countries.length > 0) return
    setIsLoadingCountries(true)
    try {
      const data = await fetchLocations()
      setCountries(data.countries)
      setCountryCode((prev) => {
        const exists = data.countries.some(
          (c) => c.country_code.toUpperCase() === prev.toUpperCase()
        )
        return exists ? prev : data.default_country_code || "US"
      })
    } catch {
      // Non-fatal; Hunt controls remain usable with fallback code or retry.
    } finally {
      setIsLoadingCountries(false)
    }
  }

  function scrollTimelineIntoView() {
    window.requestAnimationFrame(() => {
      const node = timelineSectionRef.current
      if (!node || typeof node.scrollIntoView !== "function") return
      const prefersReducedMotion =
        typeof window.matchMedia === "function" &&
        window.matchMedia("(prefers-reduced-motion: reduce)").matches
      node.scrollIntoView({
        behavior: prefersReducedMotion ? "auto" : "smooth",
        block: "nearest",
      })
    })
  }

  async function handleConnect(authCode: string): Promise<boolean> {
    setIsConnecting(true)
    setErrorCode(null)
    setStatusNotice(null)
    setCheckReport(null)
    setCheckErrorCode(null)
    setHuntErrorCode(null)
    setHuntResult(null)
    setRolls([])
    setHuntTerminalState(null)
    setRateLimit(null)
    try {
      const data = await connectWithAuthCode(authCode)
      setOverview(data)
      setMaxRolls((prev) =>
        Math.min(
          Math.max(prev || data.limits.max_rolls_default, 1),
          data.limits.max_rolls_hard_limit
        )
      )
      void ensureLocationsLoaded()
      return true
    } catch (err) {
      setErrorCode(err instanceof ApiError ? err.errorCode : "UNKNOWN_ERROR")
      return false
    } finally {
      setIsConnecting(false)
    }
  }

  async function handleCheckProxy() {
    setIsCheckingProxy(true)
    setCheckErrorCode(null)
    try {
      const result = await checkCurrentProxy()
      setCheckReport(result.report)
      setOverview((prev) => ({
        ...prev,
        proxy_count: 1,
        proxies: [result.proxy],
        pro_multi_proxy_blocked: false,
      }))
      setHuntResult((prev) =>
        prev
          ? {
              ...prev,
              proxy: result.proxy,
              report: result.report,
            }
          : null
      )
    } catch (err) {
      const code = err instanceof ApiError ? err.errorCode : "UNKNOWN_ERROR"
      if (code === "SESSION_EXPIRED") {
        setOverview((prev) => ({
          ...DEFAULT_OVERVIEW,
          limits: prev.limits,
        }))
        setCheckReport(null)
        setErrorCode(code)
      } else {
        setCheckErrorCode(code)
      }
    } finally {
      setIsCheckingProxy(false)
    }
  }

  async function handleDisconnect() {
    setIsDisconnecting(true)
    setErrorCode(null)
    setCheckReport(null)
    setCheckErrorCode(null)
    setHuntErrorCode(null)
    setHuntResult(null)
    setRateLimit(null)
    huntAbortRef.current?.abort()
    try {
      await revokeCurrentSession()
      setOverview((prev) => ({
        ...DEFAULT_OVERVIEW,
        limits: prev.limits,
      }))
      setIsHunting(false)
      setIsCancelling(false)
      setStatusNotice(dictionaries[locale].session.revokedNotice)
    } catch (err) {
      setErrorCode(err instanceof ApiError ? err.errorCode : "UNKNOWN_ERROR")
    } finally {
      setIsDisconnecting(false)
    }
  }

  function handleDismissTimeline() {
    if (isHunting) return
    setRolls([])
    setHuntTerminalState(null)
    setRateLimit(null)
  }

  function handleHuntEvent(ev: HuntSseEvent) {
    switch (ev.event) {
      case "hunt_started":
        setActiveHuntMeta({
          countryName: ev.data.country_name,
          maxRolls: ev.data.max_rolls,
        })
        scrollTimelineIntoView()
        break

      case "roll_started":
        setRateLimit(null)
        setRolls((prev) => {
          const filtered = prev.filter(
            (item) => item.rollNumber !== ev.data.roll_number
          )
          return [
            ...filtered,
            {
              rollNumber: ev.data.roll_number,
              maxRolls: ev.data.max_rolls,
              locationLabel: ev.data.location_label,
              status: "running",
              phase: "creating_proxy",
              stageStatuses: {},
            },
          ]
        })
        break

      case "roll_progress":
        setRolls((prev) =>
          prev.map((item) => {
            if (item.rollNumber !== ev.data.roll_number) return item
            if (ev.data.phase === "creating_proxy") {
              return { ...item, phase: "creating_proxy" }
            }
            if (ev.data.phase === "warming_up") {
              return {
                ...item,
                phase: "warming_up",
                warmupSeconds: ev.data.warmup_seconds,
              }
            }
            const nextStages = { ...item.stageStatuses }
            if (ev.data.stage && ev.data.stage_status) {
              nextStages[ev.data.stage] = ev.data.stage_status
            }
            return {
              ...item,
              phase: "screening",
              stageStatuses: nextStages,
              liveIp: ev.data.ip ?? item.liveIp,
            }
          })
        )
        break

      case "rate_limited":
        setRateLimit({
          rollNumber: ev.data.roll_number,
          secondsRemaining: ev.data.cooldown_seconds,
          message: ev.data.message,
        })
        break

      case "roll_result":
        setRateLimit(null)
        setRolls((prev) =>
          prev.map((item) =>
            item.rollNumber === ev.data.roll_number
              ? {
                  ...item,
                  status: ev.data.passed ? "passed" : "failed",
                  phase: "done",
                  liveIp: ev.data.report?.ip ?? item.liveIp,
                  proxy: ev.data.proxy,
                  report: ev.data.report,
                  error: ev.data.error,
                }
              : item
          )
        )
        if (ev.data.proxy) {
          const latestProxy = ev.data.proxy
          setOverview((prev) => ({
            ...prev,
            proxy_count: 1,
            proxies: [latestProxy],
            pro_multi_proxy_blocked: false,
          }))
          setCheckReport(ev.data.report ?? null)
        }
        break

      case "hunt_succeeded":
        setRateLimit(null)
        setHuntResult(ev.data)
        setCheckReport(ev.data.report)
        if (ev.data.session_revoked) {
          setOverview((prev) => ({
            ...DEFAULT_OVERVIEW,
            limits: prev.limits,
          }))
        } else {
          setOverview((prev) => ({
            ...prev,
            proxy_count: 1,
            proxies: [ev.data.proxy],
            pro_multi_proxy_blocked: false,
          }))
        }
        break

      case "hunt_exhausted":
        setRateLimit(null)
        setHuntTerminalState({
          kind: "exhausted",
          rollsAttempted: ev.data.rolls_attempted,
          maxRolls: ev.data.max_rolls,
        })
        break

      case "hunt_cancelled":
        setRateLimit(null)
        setHuntTerminalState({
          kind: "cancelled",
          rollsAttempted: ev.data.rolls_attempted,
        })
        break

      case "hunt_error":
        setRateLimit(null)
        setHuntErrorCode(ev.data.error_code)
        if (ev.data.error_code === "SESSION_EXPIRED") {
          setOverview((prev) => ({
            ...DEFAULT_OVERVIEW,
            limits: prev.limits,
          }))
          setErrorCode("SESSION_EXPIRED")
        }
        break
    }
  }

  async function launchHunt(confirmReplace: boolean) {
    const selectedCountry = countries.find(
      (c) => c.country_code.toUpperCase() === countryCode.toUpperCase()
    )
    const boundedMaxRolls = clampMaxRolls(maxRolls, overview.limits)
    if (boundedMaxRolls !== maxRolls) {
      setMaxRolls(boundedMaxRolls)
    }
    setConfirmDialogOpen(false)
    setHuntErrorCode(null)
    setRateLimit(null)
    setIsHunting(true)
    setIsCancelling(false)

    const controller = new AbortController()
    huntAbortRef.current = controller
    let streamOpened = false

    try {
      await streamHunt(
        {
          country_code: countryCode,
          max_rolls: boundedMaxRolls,
          confirm_replace: confirmReplace,
          revoke_on_success: revokeOnSuccess,
        },
        {
          onEvent: (ev) => {
            if (!streamOpened) {
              streamOpened = true
              setHuntResult(null)
              setCheckReport(null)
              setCheckErrorCode(null)
              setHuntTerminalState(null)
              setRolls([])
              setActiveHuntMeta({
                countryName: selectedCountry?.name ?? countryCode,
                maxRolls: boundedMaxRolls,
              })
            }
            handleHuntEvent(ev)
          },
          signal: controller.signal,
        }
      )
    } catch (err) {
      const code = err instanceof ApiError ? err.errorCode : "NETWORK_ERROR"
      if (code === "CONFIRM_REPLACE_REQUIRED") {
        setOverview((prev) => ({
          ...prev,
          proxy_count: Math.max(prev.proxy_count, 1),
        }))
        setConfirmDialogOpen(true)
      } else if (code === "SESSION_EXPIRED") {
        setOverview((prev) => ({
          ...DEFAULT_OVERVIEW,
          limits: prev.limits,
        }))
        setErrorCode(code)
      } else {
        setHuntErrorCode(code)
      }
    } finally {
      huntAbortRef.current = null
      setIsHunting(false)
      setIsCancelling(false)
      setRateLimit(null)
    }
  }

  function handleRequestStartHunt() {
    if (overview.pro_multi_proxy_blocked || overview.proxy_count > 1) {
      setHuntErrorCode("PRO_MULTI_PROXY_UNSUPPORTED")
      return
    }
    if (overview.proxy_count === 1) {
      setConfirmDialogOpen(true)
      return
    }
    void launchHunt(false)
  }

  async function handleCancelHunt() {
    setIsCancelling(true)
    try {
      await cancelActiveHunt()
    } catch (err) {
      if (err instanceof ApiError && err.errorCode === "SESSION_EXPIRED") {
        huntAbortRef.current?.abort()
        setOverview((prev) => ({
          ...DEFAULT_OVERVIEW,
          limits: prev.limits,
        }))
        setErrorCode("SESSION_EXPIRED")
      }
    }
  }

  const resolvedTimelineCountryName =
    activeHuntMeta.countryName ??
    countries.find(
      (c) => c.country_code.toUpperCase() === countryCode.toUpperCase()
    )?.name ??
    (countryCode || dictionaries[locale].hunt.unknownCountryFallback)

  const pinnedRevokedWin = Boolean(huntResult && !overview.connected)

  return (
    <div className="flex min-h-screen flex-col bg-background text-foreground">
      <Header
        locale={locale}
        onLocaleChange={setLocale}
        theme={theme}
        onThemeChange={setTheme}
      />

      <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-6 px-4 py-6 sm:py-8">
        {isInitialLoading ? (
          <Card>
            <CardHeader className="flex flex-col gap-2">
              <Skeleton className="h-5 w-48" />
              <Skeleton className="h-4 w-72" />
            </CardHeader>
            <CardContent className="flex flex-col gap-3">
              <Skeleton className="h-9 w-full" />
              <Skeleton className="h-4 w-56" />
            </CardContent>
          </Card>
        ) : (
          <>
            {pinnedRevokedWin && huntResult && (
              <ExistingProxyPanel
                locale={locale}
                proxies={[huntResult.proxy]}
                proMultiProxyBlocked={false}
                isCheckingProxy={isCheckingProxy}
                checkReport={huntResult.report}
                checkErrorCode={checkErrorCode}
                onCheckProxy={handleCheckProxy}
                huntResult={huntResult}
                sessionConnected={false}
                isHunting={isHunting}
                onRollAgain={handleRequestStartHunt}
              />
            )}

            <SessionCard
              locale={locale}
              connected={overview.connected}
              idleTimeoutSeconds={overview.limits.session_idle_timeout_seconds}
              isConnecting={isConnecting}
              isDisconnecting={isDisconnecting}
              errorCode={errorCode}
              statusNotice={statusNotice}
              onConnect={handleConnect}
              onDisconnect={handleDisconnect}
            />

            {overview.connected && (
              <>
                <ExistingProxyPanel
                  locale={locale}
                  proxies={overview.proxies}
                  proMultiProxyBlocked={overview.pro_multi_proxy_blocked}
                  isCheckingProxy={isCheckingProxy}
                  checkReport={checkReport}
                  checkErrorCode={checkErrorCode}
                  onCheckProxy={handleCheckProxy}
                  huntResult={huntResult}
                  sessionConnected={overview.connected}
                  isHunting={isHunting}
                  onRollAgain={handleRequestStartHunt}
                />

                <div className="flex flex-col gap-4">
                  <HuntControls
                    locale={locale}
                    countries={countries}
                    isLoadingCountries={isLoadingCountries}
                    countryCode={countryCode}
                    onCountryChange={setCountryCode}
                    maxRolls={maxRolls}
                    onMaxRollsChange={setMaxRolls}
                    revokeOnSuccess={revokeOnSuccess}
                    onRevokeOnSuccessChange={setRevokeOnSuccess}
                    limits={overview.limits}
                    proxyCount={overview.proxy_count}
                    existingProxy={overview.proxies[0] ?? null}
                    checkReport={huntResult?.report ?? checkReport}
                    isCheckingProxy={isCheckingProxy}
                    onCheckCurrentProxy={handleCheckProxy}
                    proMultiProxyBlocked={overview.pro_multi_proxy_blocked}
                    isHunting={isHunting}
                    isCancelling={isCancelling}
                    confirmDialogOpen={confirmDialogOpen}
                    onConfirmDialogOpenChange={setConfirmDialogOpen}
                    huntErrorCode={huntErrorCode}
                    onRequestStartHunt={handleRequestStartHunt}
                    onConfirmReplaceAndStart={() => void launchHunt(true)}
                    onCancelHunt={handleCancelHunt}
                  />

                  <div ref={timelineSectionRef}>
                    <RollTimeline
                      locale={locale}
                      countryName={resolvedTimelineCountryName}
                      maxRolls={activeHuntMeta.maxRolls}
                      rolls={rolls}
                      rateLimit={rateLimit}
                      terminalState={huntTerminalState}
                      isHunting={isHunting}
                      canRestart={
                        overview.connected &&
                        !overview.pro_multi_proxy_blocked &&
                        !isHunting
                      }
                      onRestartHunt={handleRequestStartHunt}
                      onDismiss={handleDismissTimeline}
                    />
                  </div>
                </div>
              </>
            )}

            {!overview.connected && (
              <div ref={timelineSectionRef}>
                <RollTimeline
                  locale={locale}
                  countryName={resolvedTimelineCountryName}
                  maxRolls={activeHuntMeta.maxRolls}
                  rolls={rolls}
                  rateLimit={rateLimit}
                  terminalState={huntTerminalState}
                  isHunting={isHunting}
                  canRestart={false}
                  onRestartHunt={handleRequestStartHunt}
                  onDismiss={handleDismissTimeline}
                />
              </div>
            )}
          </>
        )}
      </main>

      <Footer
        locale={locale}
        idleMinutes={
          overview?.limits.session_idle_timeout_seconds
            ? Math.max(
                1,
                Math.round(overview.limits.session_idle_timeout_seconds / 60)
              )
            : undefined
        }
      />
    </div>
  )
}

export default App
