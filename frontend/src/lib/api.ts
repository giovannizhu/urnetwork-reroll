export interface ProxySummary {
  client_id: string
  description: string
  https_proxy_url: string
  http_basic_url: string | null
  curl_command: string | null
  created_at: string | null
}

export interface ServerLimits {
  max_rolls_default: number
  max_rolls_hard_limit: number
  session_idle_timeout_seconds: number
  max_concurrent_hunts_per_ip?: number
  max_concurrent_hunts_global?: number
}

export interface HealthResponse {
  status: "ok"
  limits: ServerLimits
}

export interface SessionOverviewResponse {
  connected: boolean
  proxy_count: number
  proxies: ProxySummary[]
  pro_multi_proxy_blocked: boolean
  limits: ServerLimits
}

export interface RevokeResponse {
  revoked: boolean
}

export type StageStatus = "pass" | "fail" | "info" | "degraded" | "error" | "skipped"

export interface StageOutcome {
  stage: string
  status: StageStatus
  reason: string | null
  data: Record<string, unknown>
}

export interface ExitDiagnostics {
  ippure_fraud_score: number | null
  ippure_is_residential: boolean | null
  ippure_is_broadcast: boolean | null
  proxycheck_type: string | null
  proxycheck_proxy: string | null
  proxycheck_risk: number | null
  proxycheck_devices_address: number | null
  proxycheck_devices_subnet: number | null
  scamalytics_score: number | null
  scamalytics_risk: string | null
  scamalytics_blacklisted: boolean | null
  rdap_port43: string | null
}

export interface ExitReport {
  ip: string | null
  observed_ips: string[]
  passed: boolean
  degraded: boolean
  exit_drift: boolean
  isp: string | null
  asn: string | null
  city: string | null
  region: string | null
  country_code: string | null
  stages: Record<string, StageOutcome>
  diagnostics: ExitDiagnostics
}

export interface ProxyCheckResponse {
  proxy: ProxySummary
  report: ExitReport
}

export interface LocationOption {
  location_id: string
  country_code: string
  name: string
  provider_count: number
  stable: boolean
}

export interface LocationsResponse {
  countries: LocationOption[]
  default_country_code: string
  limits: ServerLimits
}

export interface StartHuntRequest {
  country_code: string
  max_rolls: number
  confirm_replace: boolean
  revoke_on_success: boolean
}

export interface CancelHuntResponse {
  cancelled: boolean
}

export interface HuntStartedPayload {
  hunt_id: string
  country_code: string
  country_name: string
  max_rolls: number
  revoke_on_success: boolean
}

export interface RollStartedPayload {
  roll_number: number
  max_rolls: number
  location_id: string
  location_label: string
}

export type ScreeningStageName =
  | "single_exit"
  | "ippure"
  | "proxycheck"
  | "scamalytics"
  | "rdap"

export type RollProgressPhase =
  | "creating_proxy"
  | "warming_up"
  | "screening_stage"

export interface RollProgressPayload {
  roll_number: number
  max_rolls: number
  phase: RollProgressPhase
  warmup_seconds?: number
  stage?: ScreeningStageName
  stage_status?: "running" | StageStatus
  ip?: string
}

export interface RateLimitedPayload {
  roll_number: number
  cooldown_seconds: number
  message: string
}

export interface RollResultPayload {
  roll_number: number
  max_rolls: number
  passed: boolean
  proxy?: ProxySummary
  report?: ExitReport
  error?: string
}

export interface HuntSucceededPayload {
  roll_number: number
  proxy: ProxySummary
  report: ExitReport
  session_revoked: boolean
}

export interface HuntExhaustedPayload {
  rolls_attempted: number
  max_rolls: number
}

export interface HuntCancelledPayload {
  rolls_attempted: number
}

export interface HuntErrorPayload {
  error_code: string
  message: string
}

export type HuntSseEvent =
  | { event: "hunt_started"; data: HuntStartedPayload }
  | { event: "roll_started"; data: RollStartedPayload }
  | { event: "roll_progress"; data: RollProgressPayload }
  | { event: "rate_limited"; data: RateLimitedPayload }
  | { event: "roll_result"; data: RollResultPayload }
  | { event: "hunt_succeeded"; data: HuntSucceededPayload }
  | { event: "hunt_exhausted"; data: HuntExhaustedPayload }
  | { event: "hunt_cancelled"; data: HuntCancelledPayload }
  | { event: "hunt_error"; data: HuntErrorPayload }

export class ApiError extends Error {
  readonly status: number
  readonly errorCode: string

  constructor(status: number, errorCode: string, message: string) {
    super(message)
    this.name = "ApiError"
    this.status = status
    this.errorCode = errorCode
  }
}

async function parseJsonOrNull(response: Response): Promise<unknown> {
  const text = await response.text()
  if (!text) return null
  try {
    return JSON.parse(text)
  } catch {
    return null
  }
}

function toApiError(status: number, payload: unknown): ApiError {
  if (payload && typeof payload === "object") {
    const record = payload as Record<string, unknown>
    const code =
      typeof record.error_code === "string" ? record.error_code : "UNKNOWN_ERROR"
    const message =
      typeof record.message === "string" ? record.message : "Request failed"
    return new ApiError(status, code, message)
  }
  return new ApiError(status, "UNKNOWN_ERROR", "Request failed")
}

async function requestJson<T>(
  url: string,
  options: {
    method?: "GET" | "POST"
    body?: unknown
  } = {}
): Promise<T> {
  const method = options.method ?? "GET"
  const hasBody = options.body !== undefined
  let resp: Response
  try {
    resp = await fetch(url, {
      method,
      credentials: "same-origin",
      headers: {
        ...(hasBody ? { "Content-Type": "application/json" } : {}),
        Accept: "application/json",
      },
      body: hasBody ? JSON.stringify(options.body) : undefined,
    })
  } catch {
    throw new ApiError(0, "NETWORK_ERROR", "Network error")
  }

  const data = await parseJsonOrNull(resp)
  if (!resp.ok) {
    throw toApiError(resp.status, data)
  }
  return data as T
}

export async function fetchCurrentSession(): Promise<SessionOverviewResponse> {
  return requestJson<SessionOverviewResponse>("/api/sessions/current")
}

export async function connectWithAuthCode(
  authCode: string
): Promise<SessionOverviewResponse> {
  return requestJson<SessionOverviewResponse>("/api/sessions", {
    method: "POST",
    body: { auth_code: authCode },
  })
}

export async function revokeCurrentSession(): Promise<RevokeResponse> {
  return requestJson<RevokeResponse>("/api/sessions/revoke", {
    method: "POST",
  })
}

export function sendUnloadRevokeBeacon(): void {
  const url = "/api/sessions/revoke?reason=unload"
  if (typeof navigator !== "undefined" && typeof navigator.sendBeacon === "function") {
    const sent = navigator.sendBeacon(url, new Blob([""], { type: "text/plain" }))
    if (sent) return
  }
  if (typeof fetch === "function") {
    void fetch(url, {
      method: "POST",
      keepalive: true,
      credentials: "same-origin",
    }).catch(() => {
      // Best-effort during page unload.
    })
  }
}

export async function checkCurrentProxy(
  targetCountry?: string
): Promise<ProxyCheckResponse> {
  return requestJson<ProxyCheckResponse>("/api/proxy/check", {
    method: "POST",
    body: targetCountry ? { target_country: targetCountry } : undefined,
  })
}

export async function fetchLocations(): Promise<LocationsResponse> {
  return requestJson<LocationsResponse>("/api/locations")
}

export async function cancelActiveHunt(): Promise<CancelHuntResponse> {
  return requestJson<CancelHuntResponse>("/api/hunts/cancel", {
    method: "POST",
  })
}

function parseSseBlock(block: string): HuntSseEvent | null {
  const lines = block.split(/\r?\n/)
  let eventName = ""
  const dataLines: string[] = []

  for (const line of lines) {
    if (!line || line.startsWith(":")) {
      continue
    }
    if (line.startsWith("event:")) {
      eventName = line.slice("event:".length).trim()
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice("data:".length).trimStart())
    }
  }

  if (!eventName || dataLines.length === 0) {
    return null
  }

  try {
    const parsed = JSON.parse(dataLines.join("\n"))
    return { event: eventName, data: parsed } as HuntSseEvent
  } catch {
    return null
  }
}

export async function streamHunt(
  params: StartHuntRequest,
  options: {
    onEvent: (event: HuntSseEvent) => void
    signal?: AbortSignal
  }
): Promise<void> {
  let resp: Response
  try {
    resp = await fetch("/api/hunts", {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
      },
      body: JSON.stringify(params),
      signal: options.signal,
    })
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      return
    }
    throw new ApiError(0, "NETWORK_ERROR", "Network error")
  }

  if (!resp.ok) {
    const data = await parseJsonOrNull(resp)
    throw toApiError(resp.status, data)
  }

  if (!resp.body) {
    throw new ApiError(502, "UPSTREAM_ERROR", "Empty SSE response body")
  }

  const reader = resp.body.getReader()
  const decoder = new TextDecoder("utf-8")
  let buffer = ""

  try {
    while (true) {
      const { value, done } = await reader.read()
      if (done) {
        buffer += decoder.decode()
        break
      }
      buffer += decoder.decode(value, { stream: true })

      const blocks = buffer.split(/\r?\n\r?\n/)
      buffer = blocks.pop() ?? ""
      for (const block of blocks) {
        const parsed = parseSseBlock(block)
        if (parsed) {
          options.onEvent(parsed)
        }
      }
    }

    if (buffer.trim()) {
      const parsed = parseSseBlock(buffer)
      if (parsed) {
        options.onEvent(parsed)
      }
    }
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      return
    }
    throw err
  } finally {
    reader.releaseLock()
  }
}
