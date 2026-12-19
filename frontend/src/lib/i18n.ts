export type Locale = "zh" | "en"

const STORAGE_KEY = "urnetwork_reroll_locale"

export function detectInitialLocale(): Locale {
  if (typeof window !== "undefined") {
    try {
      const saved = window.localStorage.getItem(STORAGE_KEY)
      if (saved === "zh" || saved === "en") {
        return saved
      }
    } catch {
      // Ignore storage access errors in restricted contexts.
    }

    const candidates =
      navigator.languages && navigator.languages.length > 0
        ? navigator.languages
        : [navigator.language]
    for (const lang of candidates) {
      if (lang && lang.toLowerCase().startsWith("zh")) {
        return "zh"
      }
    }
  }
  return "en"
}

export function persistLocale(locale: Locale): void {
  if (typeof window === "undefined") return
  try {
    window.localStorage.setItem(STORAGE_KEY, locale)
  } catch {
    // Ignore storage access errors.
  }
}

export interface OnboardingStep {
  title: string
  description: string
}

export interface Messages {
  app: {
    title: string
    subtitle: string
    langLabel: string
    themeLabel: string
    themeLight: string
    themeDark: string
    themeSystem: string
    footerDisclaimerUnofficial: string
    footerZeroPersistence: string
    footerTosNotice: string
  }
  session: {
    cardTitle: string
    cardDescription: string
    authCodeLabel: string
    authCodePlaceholder: string
    authCodeHint: string
    showAuthCode: string
    hideAuthCode: string
    connect: string
    connecting: string
    disconnectAndRevoke: string
    disconnecting: string
    connectedBadge: string
    ramOnlyBadge: string
    idleNotice: (minutes: number) => string
    revokedNotice: string
    howItWorksTitle: string
    howItWorksSteps: OnboardingStep[]
  }
  proxy: {
    overviewTitle: string
    overviewDescription: string
    countLabel: (count: number) => string
    noneReadyTitle: string
    noneReadyDesc: string
    currentTitle: string
    httpsUrlLabel: string
    createdAtLabel: string
    clientIdLabel: string
    copyUrl: string
    copyHttpBasic: string
    copyCurl: string
    copied: string
    copyFailed: string
    legacyDetailsToggle: string
    httpBasicLabel: string
    curlCommandLabel: string
    proMultiProxyTitle: string
    proMultiProxyDesc: string
    checkCurrent: string
    checking: string
    recheck: string
    nonDestructiveHint: string
    createdRelativeJustNow: string
    createdRelativeMinutes: (minutes: number) => string
    createdRelativeHours: (hours: number) => string
    createdRelativeDays: (days: number) => string
  }
  screening: {
    title: string
    singleExitLock: string
    ippure: string
    proxycheck: string
    scamalytics: string
    rdap: string
    residentialBadge: string
    nonResidentialBadge: string
    exitDriftBadge: string
    exitDriftTitle: string
    exitDriftMultiDesc: (ips: string[]) => string
    exitDriftProbesDesc: (ok: number, total: number) => string
    degradedTitle: string
    degradedDesc: string
    statusPass: string
    statusFail: string
    statusDegraded: string
    statusUnavailable: string
    statusInfo: string
    statusSkipped: string
    exitIpLabel: string
    observedIpsLabel: string
    ispLabel: string
    locationLabel: string
    probesRatio: (ok: number, total: number) => string
    fraudScore: (score: number) => string
    residentialYes: string
    residentialNo: string
    broadcastYes: string
    broadcastNo: string
    riskLabel: (risk: number) => string
    proxyYes: string
    proxyNo: string
    devicesLabel: (address: number | null, subnet: number | null) => string
    scamalyticsScore: (score: number, risk: string | null) => string
    blacklistedBadge: string
    nativeRir: (port43: string) => string
  }
  hunt: {
    controlsTitle: string
    controlsDescription: string
    countryLabel: string
    countryPlaceholder: string
    countrySearchPlaceholder: string
    countryEmpty: string
    countryLoading: string
    providerCount: (count: number) => string
    stablePoolBadge: string
    maxRollsLabel: string
    maxRollsPresetsLabel: string
    maxRollsCapHint: (defaultRolls: number, hardLimit: number) => string
    maxRollsOutOfRange: (hardLimit: number) => string
    revokeOnSuccessLabel: string
    revokeOnSuccessDesc: string
    startHunt: string
    hunting: string
    cancelHunt: string
    cancelling: string
    shortcutStartHint: string
    shortcutCancelHint: string
    activeHuntBarSummary: (countryName: string, maxRolls: number) => string
    proBlockedHint: string
    confirmReplaceTitle: string
    confirmReplaceBody: string
    confirmReplaceCurrentExit: string
    confirmReplaceAlreadyResidentialWarning: string
    confirmReplaceUncheckedHint: string
    confirmReplaceCheckFirst: string
    confirmReplaceCancel: string
    confirmReplaceAction: string
    timelineTitle: string
    timelineSubtitle: (countryName: string, maxRolls: number) => string
    timelineActiveSubtitle: (
      countryName: string,
      currentRoll: number,
      maxRolls: number
    ) => string
    dismissTimeline: string
    historyButton: (count: number) => string
    historyDialogTitle: string
    historyDialogDescription: (count: number) => string
    historyEmpty: string
    previousFailedSummary: (count: number) => string
    failureTallyLabel: string
    failureTallyDatacenter: (count: number) => string
    failureTallyExitDrift: (count: number) => string
    failureTallyError: (count: number) => string
    exhaustedAdviceDrift: string
    exhaustedAdviceDatacenter: string
    progressLabel: (currentRoll: number, maxRolls: number) => string
    detectionProgressTitle: string
    stepCreateProxy: string
    stepWarmup: string
    warmupDurationLabel: (seconds: number) => string
    stepSingleExit: string
    stepIppure: string
    stepProxycheck: string
    stepDiagnostics: string
    stepStatusPending: string
    stepStatusRunning: string
    stepStatusDone: string
    stepStatusPass: string
    stepStatusFail: string
    stepStatusDegraded: string
    stepStatusError: string
    stepStatusSkipped: string
    phaseCreatingProxy: string
    phaseWarmingUp: string
    phaseWarmingUpSeconds: (seconds: number) => string
    rateLimitTitle: string
    rateLimitBanner: (rollNumber: number, secondsRemaining: number) => string
    rollCardTitle: (rollNumber: number, maxRolls: number) => string
    rollStatusRunning: string
    rollStatusPassed: string
    rollStatusFailed: string
    toggleRollDetails: string
    resultTitle: string
    resultSubtitle: (rollNumber: number) => string
    resultExitDriftTitle: string
    resultNonResidentialTitle: string
    resultRecheckFailedSubtitle: (rollNumber: number) => string
    resultSessionRevokedTitle: string
    resultSessionRevokedDesc: string
    copyHttpsProxy: string
    copied: string
    legacyDetailsToggle: string
    httpBasicLabel: string
    curlCommandLabel: string
    recheckProxy: string
    recheckingProxy: string
    rollAgain: string
    disconnectAndRevoke: string
    exhaustedTitle: string
    exhaustedBody: (attempted: number, maxRolls: number) => string
    cancelledTitle: string
    cancelledNotice: (attempted: number) => string
    liveAnnouncementRollStarted: (
      roll: number,
      maxRolls: number,
      location: string
    ) => string
    liveAnnouncementPhase: (roll: number, phase: string) => string
    liveAnnouncementRollResult: (roll: number, passed: boolean) => string
    rollErrorProxyMissing: string
    rollErrorProxyUrlMissing: string
    rollErrorFallback: string
    unknownCountryFallback: string
  }
  errors: Record<string, string> & {
    AUTH_CODE_REQUIRED: string
    NETWORK_ERROR: string
    UNKNOWN_ERROR: string
  }
}

const en: Messages = {
  app: {
    title: "URnetwork Residential Proxy Reroller",
    subtitle:
      "Inspect and manage a single-Exit Residential Proxy for URnetwork free-plan usage.",
    langLabel: "Language",
    themeLabel: "Theme",
    themeLight: "Light",
    themeDark: "Dark",
    themeSystem: "System",
    footerDisclaimerUnofficial:
      "Unofficial community tool — not affiliated with or endorsed by URnetwork.",
    footerZeroPersistence:
      "Zero persistence: your redeemed Session stays in server memory only, is never written to disk or logs, and is revoked upstream on disconnect, tab close, or 15 minutes of inactivity.",
    footerTosNotice:
      "Use at your own discretion and in accordance with URnetwork's Terms of Service.",
  },
  session: {
    cardTitle: "Connect with Auth Code",
    cardDescription:
      "Paste a single-use Auth Code generated on the URnetwork homepage to start a temporary Session.",
    authCodeLabel: "Auth Code",
    authCodePlaceholder: "Paste your URnetwork Auth Code",
    authCodeHint:
      "Auth Codes are single-use and expire after 5 minutes. Your Session credential never leaves server RAM.",
    showAuthCode: "Show Auth Code",
    hideAuthCode: "Hide Auth Code",
    connect: "Connect Session",
    connecting: "Connecting...",
    disconnectAndRevoke: "Disconnect & Revoke Session",
    disconnecting: "Revoking...",
    connectedBadge: "Session Active",
    ramOnlyBadge: "RAM-only",
    idleNotice: (minutes: number) =>
      `Auto-revokes upstream after ${minutes} minutes of inactivity or when this tab closes.`,
    revokedNotice: "Session revoked upstream and cleared from memory.",
    howItWorksTitle: "How it works",
    howItWorksSteps: [
      {
        title: "Generate a single-use Auth Code",
        description:
          "Sign in to URnetwork and create a one-time Auth Code from the homepage. Each code expires in 5 minutes.",
      },
      {
        title: "5-stage Residential screening",
        description:
          "Each Roll creates a Single-Exit Lock Proxy and verifies Exit stability, IPPure, proxycheck.io, Scamalytics, and RDAP.",
      },
      {
        title: "RAM-only ephemeral Session",
        description:
          "Credentials stay strictly in server RAM and auto-revoke upstream on disconnect, tab close, or idle timeout.",
      },
    ],
  },
  proxy: {
    overviewTitle: "Current Proxy Overview",
    overviewDescription: "Active URnetwork Proxies detected for this Session.",
    countLabel: (count: number) => (count === 1 ? "1 Proxy" : `${count} Proxies`),
    noneReadyTitle: "No active Proxy found — ready",
    noneReadyDesc:
      "No existing Proxy will be overwritten when you start a Hunt.",
    currentTitle: "Active Proxy",
    httpsUrlLabel: "HTTPS Proxy URL (preferred)",
    createdAtLabel: "Created",
    clientIdLabel: "ID",
    copyUrl: "Copy URL",
    copyHttpBasic: "Copy HTTP Basic URL",
    copyCurl: "Copy curl command",
    copied: "Copied",
    copyFailed: "Clipboard unavailable — select the code strip and copy manually.",
    legacyDetailsToggle: "Legacy HTTP Basic & curl command",
    httpBasicLabel: "HTTP Basic URL",
    curlCommandLabel: "curl test command",
    proMultiProxyTitle: "Multiple Proxies detected (Pro plan unsupported)",
    proMultiProxyDesc:
      "This tool only supports single-Proxy free-plan workflows. Automatic Proxy replacement is blocked to protect your existing Proxies.",
    checkCurrent: "Check Current Proxy",
    checking: "Checking Exit...",
    recheck: "Re-check Proxy",
    nonDestructiveHint:
      "Non-destructive inspection: evaluates the current Exit without modifying or deleting your Proxy.",
    createdRelativeJustNow: "just now",
    createdRelativeMinutes: (minutes: number) => `${minutes}m ago`,
    createdRelativeHours: (hours: number) => `${hours}h ago`,
    createdRelativeDays: (days: number) => `${days}d ago`,
  },
  screening: {
    title: "Exit Diagnostics",
    singleExitLock: "Single-Exit Lock",
    ippure: "IPPure",
    proxycheck: "proxycheck.io",
    scamalytics: "Scamalytics",
    rdap: "RDAP",
    residentialBadge: "Residential",
    nonResidentialBadge: "Non-Residential",
    exitDriftBadge: "Exit Drift",
    exitDriftTitle: "Exit Drift detected",
    exitDriftMultiDesc: (ips: string[]) =>
      `Multiple distinct Exit IPs were observed (${ips.join(", ")}). All diagnostic stages below were still collected for inspection.`,
    exitDriftProbesDesc: (ok: number, total: number) =>
      `Only ${ok}/${total} independent IP echo probes succeeded (minimum 3 required for Single-Exit Lock).`,
    degradedTitle: "proxycheck.io degraded",
    degradedDesc:
      "proxycheck.io was rate-limited or unreachable, so this Exit was evaluated without falsely rejecting an IPPure-passing Residential verdict.",
    statusPass: "Pass",
    statusFail: "Fail",
    statusDegraded: "Degraded",
    statusUnavailable: "Unavailable",
    statusInfo: "Diagnostic",
    statusSkipped: "Skipped",
    exitIpLabel: "Exit IP",
    observedIpsLabel: "Observed Exits",
    ispLabel: "ISP",
    locationLabel: "Location",
    probesRatio: (ok: number, total: number) => `${ok}/${total} probes`,
    fraudScore: (score: number) => `fraudScore: ${score}`,
    residentialYes: "Residential: Yes",
    residentialNo: "Residential: No",
    broadcastYes: "Broadcast: Yes",
    broadcastNo: "Broadcast: No",
    riskLabel: (risk: number) => `risk: ${risk}`,
    proxyYes: "proxy: yes",
    proxyNo: "proxy: no",
    devicesLabel: (address: number | null, subnet: number | null) =>
      `devices: ${address ?? "?"} / ${subnet ?? "?"}`,
    scamalyticsScore: (score: number, risk: string | null) =>
      risk ? `score: ${score} (${risk})` : `score: ${score}`,
    blacklistedBadge: "Blacklisted",
    nativeRir: (port43: string) => `RIR: ${port43}`,
  },
  hunt: {
    controlsTitle: "Start Residential Hunt",
    controlsDescription:
      "Select a target country and maximum Roll limit. Each Roll replaces your Proxy with Single-Exit Lock enabled and screens its Exit.",
    countryLabel: "Target Country",
    countryPlaceholder: "Select a country...",
    countrySearchPlaceholder: "Search country or ISO code...",
    countryEmpty: "No matching country found.",
    countryLoading: "Loading country catalog...",
    providerCount: (count: number) => `${count} providers`,
    stablePoolBadge: "Stable",
    maxRollsLabel: "Max Rolls",
    maxRollsPresetsLabel: "Quick presets",
    maxRollsCapHint: (defaultRolls: number, hardLimit: number) =>
      `Default ${defaultRolls} · Server hard limit: 1–${hardLimit} Rolls.`,
    maxRollsOutOfRange: (hardLimit: number) =>
      `Enter a value between 1 and ${hardLimit} Rolls.`,
    revokeOnSuccessLabel: "Revoke Session immediately on success",
    revokeOnSuccessDesc:
      "Deliver the winning Residential Proxy URL first, then automatically revoke this Session upstream.",
    startHunt: "Start Hunt",
    hunting: "Hunt Running...",
    cancelHunt: "Cancel Hunt",
    cancelling: "Cancelling...",
    shortcutStartHint: "Ctrl/⌘+Enter",
    shortcutCancelHint: "Esc",
    activeHuntBarSummary: (countryName: string, maxRolls: number) =>
      `Hunting ${countryName} · up to ${maxRolls} Rolls`,
    proBlockedHint:
      "Hunt is disabled because multiple active Proxies were detected on this Session.",
    confirmReplaceTitle: "Replace existing Proxy?",
    confirmReplaceBody:
      "Your Session already has 1 active Proxy. Starting a Hunt will delete it and create replacements until a Residential Exit is found or the Roll limit is reached.",
    confirmReplaceCurrentExit: "Current Proxy Exit",
    confirmReplaceAlreadyResidentialWarning:
      "Your current Proxy already passed as Residential. Replacing it will permanently delete this Residential Exit.",
    confirmReplaceUncheckedHint:
      "This Proxy's Exit has not been inspected yet. Check it first to avoid replacing an already-Residential Exit.",
    confirmReplaceCheckFirst: "Check Current Proxy first",
    confirmReplaceCancel: "Keep Current Proxy",
    confirmReplaceAction: "Replace & Start Hunt",
    timelineTitle: "Live Hunt Progress",
    timelineSubtitle: (countryName: string, maxRolls: number) =>
      `Target: ${countryName} · Up to ${maxRolls} Rolls`,
    timelineActiveSubtitle: (
      countryName: string,
      currentRoll: number,
      maxRolls: number
    ) => `Target: ${countryName} · Roll ${currentRoll} / ${maxRolls}`,
    dismissTimeline: "Dismiss",
    historyButton: (count: number) => `History (${count})`,
    historyDialogTitle: "Previous Roll History",
    historyDialogDescription: (count: number) =>
      `${count} earlier Roll${count === 1 ? "" : "s"} from this Hunt, newest first.`,
    historyEmpty: "No previous Rolls recorded yet.",
    previousFailedSummary: (count: number) => `${count} previous failed`,
    failureTallyLabel: "Rejection breakdown",
    failureTallyDatacenter: (count: number) => `${count} non-Residential`,
    failureTallyExitDrift: (count: number) => `${count} Exit Drift`,
    failureTallyError: (count: number) => `${count} upstream error`,
    exhaustedAdviceDrift:
      "Most rejections were Exit Drift — try a country with a Stable provider pool or retry later.",
    exhaustedAdviceDatacenter:
      "Most Exits were datacenter or non-Residential — try switching countries or raising Max Rolls.",
    progressLabel: (currentRoll: number, maxRolls: number) =>
      `Roll ${currentRoll} of ${maxRolls}`,
    detectionProgressTitle: "Detection Progress",
    stepCreateProxy: "Create Proxy",
    stepWarmup: "Warmup",
    warmupDurationLabel: (seconds: number) => `Warmup (${seconds}s)`,
    stepSingleExit: "Single-Exit Lock",
    stepIppure: "IPPure",
    stepProxycheck: "proxycheck.io",
    stepDiagnostics: "Diagnostics (Scamalytics · RDAP)",
    stepStatusPending: "Pending",
    stepStatusRunning: "Running",
    stepStatusDone: "Done",
    stepStatusPass: "Pass",
    stepStatusFail: "Fail",
    stepStatusDegraded: "Degraded",
    stepStatusError: "Unavailable",
    stepStatusSkipped: "Skipped",
    phaseCreatingProxy: "Creating Proxy...",
    phaseWarmingUp: "Warming up Proxy...",
    phaseWarmingUpSeconds: (seconds: number) => `Warming up (${seconds}s)...`,
    rateLimitTitle: "URnetwork create rate limit reached",
    rateLimitBanner: (rollNumber: number, secondsRemaining: number) =>
      `Roll #${rollNumber} paused for URnetwork's 5-creates-per-minute limit. Resuming automatically in ${secondsRemaining}s...`,
    rollCardTitle: (rollNumber: number, maxRolls: number) =>
      `Roll #${rollNumber} of ${maxRolls}`,
    rollStatusRunning: "Screening Exit...",
    rollStatusPassed: "Residential Pass",
    rollStatusFailed: "Rejected",
    toggleRollDetails: "Exit diagnostics",
    resultTitle: "Residential Exit Found",
    resultSubtitle: (rollNumber: number) =>
      `Matched on Roll #${rollNumber} with Single-Exit Lock verified.`,
    resultExitDriftTitle: "Exit Drift Detected",
    resultNonResidentialTitle: "Non-Residential Exit Detected",
    resultRecheckFailedSubtitle: (rollNumber: number) =>
      `Originally matched on Roll #${rollNumber}, but the latest re-check failed.`,
    resultSessionRevokedTitle: "Session revoked after delivery",
    resultSessionRevokedDesc:
      "Your Session was revoked upstream as requested. Copy your Proxy URL above — it remains usable independently of this Session.",
    copyHttpsProxy: "Copy HTTPS Proxy URL",
    copied: "Copied",
    legacyDetailsToggle: "Legacy HTTP Basic & curl command",
    httpBasicLabel: "HTTP Basic URL",
    curlCommandLabel: "curl verification command",
    recheckProxy: "Re-check Current Proxy",
    recheckingProxy: "Re-checking...",
    rollAgain: "Roll Again",
    disconnectAndRevoke: "Disconnect & Revoke Session",
    exhaustedTitle: "Hunt exhausted without a Residential Exit",
    exhaustedBody: (attempted: number, maxRolls: number) =>
      `Completed ${attempted} of ${maxRolls} Rolls without finding a passing Residential Exit. Adjust target country or Max Rolls to run another Hunt.`,
    cancelledTitle: "Hunt cancelled",
    cancelledNotice: (attempted: number) =>
      `Stopped cleanly after ${attempted} completed Roll${attempted === 1 ? "" : "s"}.`,
    liveAnnouncementRollStarted: (
      roll: number,
      maxRolls: number,
      location: string
    ) => `Roll ${roll} of ${maxRolls} started for ${location}.`,
    liveAnnouncementPhase: (roll: number, phase: string) =>
      `Roll ${roll}: ${phase}`,
    liveAnnouncementRollResult: (roll: number, passed: boolean) =>
      `Roll ${roll} ${passed ? "passed as Residential" : "rejected"}.`,
    rollErrorProxyMissing: "Created Proxy was not returned by URnetwork.",
    rollErrorProxyUrlMissing:
      "Created Proxy does not expose a usable proxy URL.",
    rollErrorFallback: "Roll failed due to an upstream error.",
    unknownCountryFallback: "Target country",
  },
  errors: {
    AUTH_CODE_REQUIRED: "Paste an Auth Code before connecting.",
    INVALID_AUTH_CODE:
      "Invalid, expired, or already-used Auth Code. Generate a fresh Auth Code from URnetwork and try again.",
    AUTH_CODE_CONFLICT:
      "Auth Code redemption conflicted with another request. Please try again with a fresh Auth Code.",
    SESSION_LIMIT_REACHED:
      "URnetwork active Session limit reached. Revoke an unused Session in URnetwork first, then reconnect.",
    SESSION_EXPIRED:
      "Your Session has expired or was revoked. Connect again with a new Auth Code.",
    UPSTREAM_ERROR:
      "URnetwork service is temporarily unavailable or returned an unexpected error. Please retry shortly.",
    PRO_MULTI_PROXY_UNSUPPORTED:
      "Multiple active Proxies detected. Only single-Proxy free-plan flows are supported.",
    CONFIRM_REPLACE_REQUIRED:
      "Explicit confirmation is required before replacing your existing Proxy.",
    NO_ACTIVE_PROXY: "No active Proxy is attached to this Session.",
    CONCURRENT_HUNT_IP_LIMIT:
      "Too many concurrent Hunts from your IP address (HTTP 429). Wait for the active Hunt to finish and try again.",
    CONCURRENT_HUNT_GLOBAL_LIMIT:
      "The service is currently at maximum global concurrent Hunt capacity (HTTP 429). Please try again shortly.",
    MAX_ROLLS_EXCEEDED: "Requested Roll count exceeds the server limit.",
    INVALID_COUNTRY:
      "Selected target country is not available in URnetwork's catalog.",
    INVALID_MAX_ROLLS: "Max Rolls must be at least 1.",
    NETWORK_ERROR:
      "Unable to reach the backend service. Check your connection and try again.",
    UNKNOWN_ERROR: "An unexpected error occurred. Please try again.",
  },
}

const zh: Messages = {
  app: {
    title: "URnetwork 家宽代理抽卡工具",
    subtitle: "面向 URnetwork 免费套餐的单出口家宽代理检测与管理工具。",
    langLabel: "界面语言",
    themeLabel: "主题模式",
    themeLight: "亮色",
    themeDark: "暗色",
    themeSystem: "跟随系统",
    footerDisclaimerUnofficial:
      "非官方社区工具 — 与 URnetwork 官方无任何隶属或背书关系。",
    footerZeroPersistence:
      "零持久化保障：兑换后的会话凭据仅保存在服务器内存中，绝不写入磁盘、数据库或日志；点击断开、关闭标签页或闲置 15 分钟后将自动向上游撤销会话。",
    footerTosNotice: "请自行评估并遵守 URnetwork 服务条款（ToS）。",
  },
  session: {
    cardTitle: "使用授权码连接会话",
    cardDescription:
      "粘贴从 URnetwork 首页一键生成的一次性授权码，建立临时内存会话。",
    authCodeLabel: "授权码",
    authCodePlaceholder: "粘贴 URnetwork 授权码",
    authCodeHint:
      "授权码为一次性凭据，有效期 5 分钟；兑换后的会话凭据绝不离开服务器内存。",
    showAuthCode: "显示授权码",
    hideAuthCode: "隐藏授权码",
    connect: "连接会话",
    connecting: "正在连接...",
    disconnectAndRevoke: "断开并撤销会话",
    disconnecting: "正在撤销...",
    connectedBadge: "会话已连接",
    ramOnlyBadge: "仅内存",
    idleNotice: (minutes: number) =>
      `闲置 ${minutes} 分钟或关闭当前标签页后，将自动向上游撤销该会话。`,
    revokedNotice: "会话已向上游撤销，并从服务器内存中清除。",
    howItWorksTitle: "使用流程",
    howItWorksSteps: [
      {
        title: "获取一次性授权码",
        description:
          "登录 URnetwork 并在首页生成单次有效的授权码，有效期为 5 分钟。",
      },
      {
        title: "5 阶段家宽筛选",
        description:
          "每次单次抽卡会创建启用单出口锁定的代理，依次核验出口稳定性、IPPure、proxycheck.io、Scamalytics 与 RDAP。",
      },
      {
        title: "仅内存会话自动撤销",
        description:
          "会话凭据仅保存在服务器内存中，点击断开、关闭标签页或闲置超时后自动向上游撤销。",
      },
    ],
  },
  proxy: {
    overviewTitle: "当前代理概览",
    overviewDescription: "当前会话下检测到的 URnetwork 活跃代理状态。",
    countLabel: (count: number) => `${count} 个代理`,
    noneReadyTitle: "当前无活跃代理 — 已就绪",
    noneReadyDesc: "开始抽卡任务时不会覆盖任何现有代理。",
    currentTitle: "当前活跃代理",
    httpsUrlLabel: "HTTPS 代理地址（推荐）",
    createdAtLabel: "创建时间",
    clientIdLabel: "代理标识",
    copyUrl: "复制地址",
    copyHttpBasic: "复制 HTTP Basic 地址",
    copyCurl: "复制 curl 命令",
    copied: "已复制",
    copyFailed: "当前环境无法访问剪贴板，请手动选中代码条复制。",
    legacyDetailsToggle: "兼容 HTTP Basic 地址与 curl 命令",
    httpBasicLabel: "HTTP Basic 地址",
    curlCommandLabel: "curl 测试命令",
    proMultiProxyTitle: "检测到多个代理（不支持 Pro 多代理套餐）",
    proMultiProxyDesc:
      "本工具仅支持单代理免费套餐流程。为保护您现有的多个代理，已自动禁用替换操作。",
    checkCurrent: "检测当前代理",
    checking: "正在检测出口...",
    recheck: "重新检测代理",
    nonDestructiveHint:
      "只读检测：仅检查当前出口并展示诊断信息，不会修改或删除您的代理。",
    createdRelativeJustNow: "刚刚",
    createdRelativeMinutes: (minutes: number) => `${minutes} 分钟前`,
    createdRelativeHours: (hours: number) => `${hours} 小时前`,
    createdRelativeDays: (days: number) => `${days} 天前`,
  },
  screening: {
    title: "出口诊断结果",
    singleExitLock: "单出口锁定",
    ippure: "IPPure",
    proxycheck: "proxycheck.io",
    scamalytics: "Scamalytics",
    rdap: "RDAP",
    residentialBadge: "家宽",
    nonResidentialBadge: "非家宽",
    exitDriftBadge: "出口漂移",
    exitDriftTitle: "检测到出口漂移",
    exitDriftMultiDesc: (ips: string[]) =>
      `观测到多个不同的出口 IP（${ips.join("、")}）。下方仍完整保留各阶段诊断结果以供排查。`,
    exitDriftProbesDesc: (ok: number, total: number) =>
      `仅 ${ok}/${total} 个独立 IP 探测返回结果（单出口锁定至少需要 3 个一致结果）。`,
    degradedTitle: "proxycheck.io 已降级",
    degradedDesc:
      "proxycheck.io 触发限流或暂时不可达，系统已降级处理，不会误杀通过 IPPure 判定为家宽的出口。",
    statusPass: "通过",
    statusFail: "未通过",
    statusDegraded: "降级",
    statusUnavailable: "不可用",
    statusInfo: "诊断",
    statusSkipped: "已跳过",
    exitIpLabel: "出口 IP",
    observedIpsLabel: "观测出口",
    ispLabel: "运营商",
    locationLabel: "地区",
    probesRatio: (ok: number, total: number) => `${ok}/${total} 一致`,
    fraudScore: (score: number) => `欺诈分: ${score}`,
    residentialYes: "家宽: 是",
    residentialNo: "家宽: 否",
    broadcastYes: "广播段: 是",
    broadcastNo: "广播段: 否",
    riskLabel: (risk: number) => `风险值: ${risk}`,
    proxyYes: "代理标记: 是",
    proxyNo: "代理标记: 否",
    devicesLabel: (address: number | null, subnet: number | null) =>
      `设备数: ${address ?? "?"} / ${subnet ?? "?"}`,
    scamalyticsScore: (score: number, risk: string | null) =>
      risk ? `评分: ${score}（${risk}）` : `评分: ${score}`,
    blacklistedBadge: "命中黑名单",
    nativeRir: (port43: string) => `RIR: ${port43}`,
  },
  hunt: {
    controlsTitle: "发起家宽抽卡任务",
    controlsDescription:
      "选择目标国家与最大单次抽卡次数。每次单次抽卡将启用单出口锁定替换代理，并自动筛选出口。",
    countryLabel: "目标国家",
    countryPlaceholder: "选择目标国家...",
    countrySearchPlaceholder: "搜索国家名称或 ISO 代码...",
    countryEmpty: "未找到匹配的国家。",
    countryLoading: "正在加载国家目录...",
    providerCount: (count: number) => `${count} 个提供方`,
    stablePoolBadge: "稳定",
    maxRollsLabel: "最大单次抽卡次数",
    maxRollsPresetsLabel: "快捷次数",
    maxRollsCapHint: (defaultRolls: number, hardLimit: number) =>
      `默认 ${defaultRolls} 次 · 服务端硬上限：1–${hardLimit} 次单次抽卡。`,
    maxRollsOutOfRange: (hardLimit: number) =>
      `请输入 1 到 ${hardLimit} 之间的单次抽卡次数。`,
    revokeOnSuccessLabel: "抽卡成功后立即撤销会话",
    revokeOnSuccessDesc:
      "先展示命中的家宽代理地址与诊断结果，再自动向上游撤销本次会话。",
    startHunt: "开始抽卡任务",
    hunting: "抽卡任务运行中...",
    cancelHunt: "取消抽卡任务",
    cancelling: "正在取消...",
    shortcutStartHint: "Ctrl/⌘+Enter",
    shortcutCancelHint: "Esc",
    activeHuntBarSummary: (countryName: string, maxRolls: number) =>
      `正在抽卡：${countryName} · 最多 ${maxRolls} 次`,
    proBlockedHint:
      "检测到当前会话存在多个活跃代理，已自动禁用抽卡任务以保护现有代理。",
    confirmReplaceTitle: "确认替换现有代理？",
    confirmReplaceBody:
      "当前会话已存在 1 个活跃代理。开始抽卡任务将删除该代理并持续替换，直到命中家宽出口或达到上限。",
    confirmReplaceCurrentExit: "当前代理出口",
    confirmReplaceAlreadyResidentialWarning:
      "注意：当前代理已通过家宽检测。继续替换将永久删除这个可用的家宽出口。",
    confirmReplaceUncheckedHint:
      "当前代理尚未检测出口质量，建议先执行只读检测，避免误删可用的家宽出口。",
    confirmReplaceCheckFirst: "先检测当前代理",
    confirmReplaceCancel: "保留当前代理",
    confirmReplaceAction: "确认替换并开始抽卡任务",
    timelineTitle: "实时抽卡任务进度",
    timelineSubtitle: (countryName: string, maxRolls: number) =>
      `目标地区：${countryName} · 最多 ${maxRolls} 次单次抽卡`,
    timelineActiveSubtitle: (
      countryName: string,
      currentRoll: number,
      maxRolls: number
    ) => `目标地区：${countryName} · 第 ${currentRoll} / ${maxRolls} 次单次抽卡`,
    dismissTimeline: "收起进度",
    historyButton: (count: number) => `历史记录 (${count})`,
    historyDialogTitle: "历史单次抽卡记录",
    historyDialogDescription: (count: number) =>
      `本次抽卡任务中已完成的 ${count} 次历史记录（按最新优先排序）。`,
    historyEmpty: "暂无历史记录。",
    previousFailedSummary: (count: number) => `此前未通过 ${count} 次`,
    failureTallyLabel: "未通过原因统计",
    failureTallyDatacenter: (count: number) => `非家宽/机房 ${count} 次`,
    failureTallyExitDrift: (count: number) => `出口漂移 ${count} 次`,
    failureTallyError: (count: number) => `上游异常 ${count} 次`,
    exhaustedAdviceDrift:
      "多数未通过由出口漂移导致，建议切换至标记为「稳定」的国家或稍后重试。",
    exhaustedAdviceDatacenter:
      "多数出口为机房或非家宽，建议切换目标国家或提高最大单次抽卡次数。",
    progressLabel: (currentRoll: number, maxRolls: number) =>
      `第 ${currentRoll} / ${maxRolls} 次单次抽卡`,
    detectionProgressTitle: "检测进度",
    stepCreateProxy: "创建代理",
    stepWarmup: "代理预热",
    warmupDurationLabel: (seconds: number) => `代理预热（${seconds} 秒）`,
    stepSingleExit: "单出口锁定",
    stepIppure: "IPPure",
    stepProxycheck: "proxycheck.io",
    stepDiagnostics: "诊断信息 (Scamalytics · RDAP)",
    stepStatusPending: "等待中",
    stepStatusRunning: "检测中",
    stepStatusDone: "已完成",
    stepStatusPass: "通过",
    stepStatusFail: "未通过",
    stepStatusDegraded: "降级",
    stepStatusError: "不可用",
    stepStatusSkipped: "已跳过",
    phaseCreatingProxy: "正在创建代理...",
    phaseWarmingUp: "代理预热中...",
    phaseWarmingUpSeconds: (seconds: number) => `代理预热中（${seconds} 秒）...`,
    rateLimitTitle: "触发 URnetwork 创建频率限制",
    rateLimitBanner: (rollNumber: number, secondsRemaining: number) =>
      `第 ${rollNumber} 次单次抽卡因 URnetwork 每分钟最多创建 5 次的限制暂停，${secondsRemaining} 秒后自动继续...`,
    rollCardTitle: (rollNumber: number, maxRolls: number) =>
      `单次抽卡 #${rollNumber} / ${maxRolls}`,
    rollStatusRunning: "正在检测出口...",
    rollStatusPassed: "命中家宽",
    rollStatusFailed: "未通过",
    toggleRollDetails: "出口诊断详情",
    resultTitle: "已命中家宽出口",
    resultSubtitle: (rollNumber: number) =>
      `在第 ${rollNumber} 次单次抽卡中通过单出口锁定与家宽筛选。`,
    resultExitDriftTitle: "检测到出口漂移",
    resultNonResidentialTitle: "检测到非家宽出口",
    resultRecheckFailedSubtitle: (rollNumber: number) =>
      `最初在第 ${rollNumber} 次单次抽卡中命中，但最新重新检测未通过。`,
    resultSessionRevokedTitle: "会话已在交付结果后自动撤销",
    resultSessionRevokedDesc:
      "已按您的设置向上游撤销会话。请复制上方代理地址，该代理不受会话撤销影响。",
    copyHttpsProxy: "复制 HTTPS 代理地址",
    copied: "已复制",
    legacyDetailsToggle: "兼容 HTTP Basic 地址与 curl 命令",
    httpBasicLabel: "HTTP Basic 地址",
    curlCommandLabel: "curl 验证命令",
    recheckProxy: "重新检测当前代理",
    recheckingProxy: "正在重新检测...",
    rollAgain: "再次抽卡",
    disconnectAndRevoke: "断开并撤销会话",
    exhaustedTitle: "抽卡任务已达上限，未命中家宽出口",
    exhaustedBody: (attempted: number, maxRolls: number) =>
      `已完成 ${attempted} / ${maxRolls} 次单次抽卡，暂未命中符合条件的家宽出口。您可以调整目标国家或上限后重新开始。`,
    cancelledTitle: "抽卡任务已取消",
    cancelledNotice: (attempted: number) =>
      `已在完成 ${attempted} 次单次抽卡后安全停止。`,
    liveAnnouncementRollStarted: (
      roll: number,
      maxRolls: number,
      location: string
    ) => `已开始第 ${roll}/${maxRolls} 次单次抽卡（${location}）。`,
    liveAnnouncementPhase: (roll: number, phase: string) =>
      `第 ${roll} 次单次抽卡：${phase}`,
    liveAnnouncementRollResult: (roll: number, passed: boolean) =>
      `第 ${roll} 次单次抽卡${passed ? "命中家宽" : "未通过"}。`,
    rollErrorProxyMissing: "URnetwork 未返回新创建的代理。",
    rollErrorProxyUrlMissing: "新创建的代理未包含可用的代理地址。",
    rollErrorFallback: "本次单次抽卡因上游异常失败。",
    unknownCountryFallback: "目标国家",
  },
  errors: {
    AUTH_CODE_REQUIRED: "请先粘贴授权码后再连接会话。",
    INVALID_AUTH_CODE:
      "授权码无效、已过期或已被使用。请前往 URnetwork 重新生成授权码后再试。",
    AUTH_CODE_CONFLICT:
      "授权码兑换发生请求冲突，请重新生成授权码后再试。",
    SESSION_LIMIT_REACHED:
      "URnetwork 活跃会话数量已达上限。请先在 URnetwork 中撤销旧会话后再重新连接。",
    SESSION_EXPIRED: "当前会话已过期或已被撤销，请使用新的授权码重新连接。",
    UPSTREAM_ERROR:
      "URnetwork 上游服务暂时不可用或返回异常，请稍后重试。",
    PRO_MULTI_PROXY_UNSUPPORTED:
      "检测到多个活跃代理，本工具仅支持免费套餐单代理流程。",
    CONFIRM_REPLACE_REQUIRED: "替换现有代理前需要您的明确确认。",
    NO_ACTIVE_PROXY: "当前会话下没有活跃代理。",
    CONCURRENT_HUNT_IP_LIMIT:
      "您当前 IP 的并发抽卡任务已达上限（HTTP 429），请等待当前任务结束后重试。",
    CONCURRENT_HUNT_GLOBAL_LIMIT:
      "服务当前全局并发抽卡任务已满（HTTP 429），请稍后再试。",
    MAX_ROLLS_EXCEEDED: "请求的单次抽卡上限超出服务器允许范围。",
    INVALID_COUNTRY: "所选目标国家不在 URnetwork 可用目录中。",
    INVALID_MAX_ROLLS: "最大单次抽卡次数至少为 1。",
    NETWORK_ERROR: "无法连接到后端服务，请检查网络后重试。",
    UNKNOWN_ERROR: "发生未知错误，请稍后重试。",
  },
}

export const dictionaries: Record<Locale, Messages> = { en, zh }

export function translateErrorCode(
  locale: Locale,
  errorCode: string | null
): string {
  const dict = dictionaries[locale].errors
  if (!errorCode) return dict.UNKNOWN_ERROR
  return dict[errorCode] ?? dict.UNKNOWN_ERROR
}

export function translateRollError(
  locale: Locale,
  rawError: string | undefined
): string | null {
  if (!rawError) return null
  const t = dictionaries[locale].hunt
  const normalized = rawError.trim()
  if (!normalized) return t.rollErrorFallback
  if (normalized === "Created Proxy was not returned by URnetwork.") {
    return t.rollErrorProxyMissing
  }
  if (normalized === "Created Proxy does not expose a usable proxy URL.") {
    return t.rollErrorProxyUrlMissing
  }
  if (locale === "zh" && /^[A-Za-z0-9\s.,:;'"()\-_/!?]+$/.test(normalized)) {
    return `${t.rollErrorFallback}（${normalized}）`
  }
  return normalized
}

export function formatProxyCreatedAt(
  iso: string | null,
  locale: Locale
): string | null {
  if (!iso) return null
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) {
    return iso
  }

  const p = dictionaries[locale].proxy
  const formatted = new Intl.DateTimeFormat(
    locale === "zh" ? "zh-CN" : "en-US",
    {
      dateStyle: "medium",
      timeStyle: "short",
    }
  ).format(date)

  const diffMs = Date.now() - date.getTime()
  if (diffMs < 0) {
    return formatted
  }
  const diffMinutes = Math.floor(diffMs / 60_000)
  let relative: string | null = null
  if (diffMinutes < 1) {
    relative = p.createdRelativeJustNow
  } else if (diffMinutes < 60) {
    relative = p.createdRelativeMinutes(diffMinutes)
  } else {
    const diffHours = Math.floor(diffMinutes / 60)
    if (diffHours < 24) {
      relative = p.createdRelativeHours(diffHours)
    } else {
      const diffDays = Math.floor(diffHours / 24)
      if (diffDays <= 30) {
        relative = p.createdRelativeDays(diffDays)
      }
    }
  }

  return relative ? `${formatted} · ${relative}` : formatted
}
