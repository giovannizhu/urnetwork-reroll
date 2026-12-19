import { type FormEvent, useState } from "react"
import {
  AlertCircleIcon,
  CheckCircle2Icon,
  EyeIcon,
  EyeOffIcon,
  KeyRoundIcon,
  LogOutIcon,
} from "lucide-react"

import { Alert, AlertDescription } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import {
  Field,
  FieldDescription,
  FieldGroup,
  FieldLabel,
} from "@/components/ui/field"
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
} from "@/components/ui/input-group"
import { Spinner } from "@/components/ui/spinner"
import { dictionaries, translateErrorCode, type Locale } from "@/lib/i18n"

interface SessionCardProps {
  locale: Locale
  connected: boolean
  idleTimeoutSeconds: number
  isConnecting: boolean
  isDisconnecting: boolean
  errorCode: string | null
  statusNotice: string | null
  onConnect: (authCode: string) => Promise<boolean>
  onDisconnect: () => Promise<void>
}

export function SessionCard({
  locale,
  connected,
  idleTimeoutSeconds,
  isConnecting,
  isDisconnecting,
  errorCode,
  statusNotice,
  onConnect,
  onDisconnect,
}: SessionCardProps) {
  const [authCode, setAuthCode] = useState("")
  const [showAuthCode, setShowAuthCode] = useState(false)
  const [localError, setLocalError] = useState<string | null>(null)
  const t = dictionaries[locale].session

  const idleMinutes = Math.max(1, Math.round(idleTimeoutSeconds / 60))
  const effectiveErrorCode = localError ?? errorCode
  const errorMessage = effectiveErrorCode
    ? translateErrorCode(locale, effectiveErrorCode)
    : null

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const trimmed = authCode.trim()
    if (!trimmed) {
      setLocalError("AUTH_CODE_REQUIRED")
      return
    }
    setLocalError(null)
    const ok = await onConnect(trimmed)
    if (ok) {
      setAuthCode("")
      setShowAuthCode(false)
    }
  }

  if (connected) {
    return (
      <section
        aria-label={t.connectedBadge}
        data-testid="session-status-bar"
        className="flex flex-col gap-3 rounded-xl border border-border bg-card px-4 py-3 text-card-foreground sm:flex-row sm:items-center sm:justify-between"
      >
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5 text-sm font-semibold text-foreground">
              <CheckCircle2Icon
                className="size-4 shrink-0 text-status-pass"
                aria-hidden="true"
              />
              {t.connectedBadge}
            </span>
            <Badge
              variant="outline"
              className="border-status-pass-border bg-status-pass-surface text-status-pass-fg"
            >
              {t.ramOnlyBadge}
            </Badge>
          </div>
          <p className="text-xs text-muted-foreground text-pretty">
            {t.idleNotice(idleMinutes)}
          </p>
        </div>

        <Button
          type="button"
          variant="outline"
          size="sm"
          className="min-h-10 w-full shrink-0 sm:min-h-8 sm:w-auto"
          disabled={isDisconnecting}
          onClick={() => void onDisconnect()}
          data-testid="disconnect-session-button"
        >
          {isDisconnecting ? (
            <Spinner data-icon="inline-start" />
          ) : (
            <LogOutIcon data-icon="inline-start" />
          )}
          {isDisconnecting ? t.disconnecting : t.disconnectAndRevoke}
        </Button>
      </section>
    )
  }

  const describedBy = errorMessage
    ? "auth-code-error auth-code-hint"
    : "auth-code-hint"

  return (
    <div className="flex flex-col gap-5">
      <Card>
        <form
          className="flex flex-col gap-(--card-spacing)"
          onSubmit={(e) => void handleSubmit(e)}
          noValidate
        >
          <CardHeader>
            <CardTitle>{t.cardTitle}</CardTitle>
            <CardDescription>{t.cardDescription}</CardDescription>
          </CardHeader>

          <CardContent className="flex flex-col gap-4">
            {statusNotice && !errorMessage && (
              <Alert role="status">
                <CheckCircle2Icon className="text-status-pass" />
                <AlertDescription>{statusNotice}</AlertDescription>
              </Alert>
            )}

            {errorMessage && (
              <Alert id="auth-code-error" variant="destructive">
                <AlertCircleIcon />
                <AlertDescription>{errorMessage}</AlertDescription>
              </Alert>
            )}

            <FieldGroup>
              <Field data-invalid={errorMessage ? "true" : undefined}>
                <FieldLabel htmlFor="auth-code-input">
                  {t.authCodeLabel}
                </FieldLabel>
                <InputGroup className="h-auto min-h-11 sm:min-h-9">
                  <InputGroupInput
                    id="auth-code-input"
                    name="auth_code"
                    type={showAuthCode ? "text" : "password"}
                    autoComplete="off"
                    spellCheck={false}
                    placeholder={t.authCodePlaceholder}
                    value={authCode}
                    disabled={isConnecting}
                    aria-invalid={errorMessage ? true : undefined}
                    aria-describedby={describedBy}
                    className="h-auto min-h-10 text-base sm:min-h-8 sm:text-sm"
                    onChange={(e) => {
                      setAuthCode(e.target.value)
                      if (localError) setLocalError(null)
                    }}
                  />
                  <InputGroupAddon align="inline-end">
                    <InputGroupButton
                      type="button"
                      size="icon-sm"
                      disabled={isConnecting}
                      aria-label={
                        showAuthCode ? t.hideAuthCode : t.showAuthCode
                      }
                      aria-pressed={showAuthCode}
                      title={showAuthCode ? t.hideAuthCode : t.showAuthCode}
                      className="min-h-10 min-w-10 sm:min-h-7 sm:min-w-7"
                      onClick={() => setShowAuthCode((prev) => !prev)}
                      data-testid="auth-code-visibility-toggle"
                    >
                      {showAuthCode ? (
                        <EyeOffIcon className="size-4" aria-hidden="true" />
                      ) : (
                        <EyeIcon className="size-4" aria-hidden="true" />
                      )}
                    </InputGroupButton>
                  </InputGroupAddon>
                </InputGroup>
                <FieldDescription id="auth-code-hint">
                  {t.authCodeHint}
                </FieldDescription>
              </Field>
            </FieldGroup>
          </CardContent>

          <CardFooter className="justify-end">
            <Button
              type="submit"
              className="min-h-11 w-full sm:min-h-9 sm:w-auto"
              disabled={isConnecting}
            >
              {isConnecting ? (
                <Spinner data-icon="inline-start" />
              ) : (
                <KeyRoundIcon data-icon="inline-start" />
              )}
              {isConnecting ? t.connecting : t.connect}
            </Button>
          </CardFooter>
        </form>
      </Card>

      <section
        aria-labelledby="how-it-works-heading"
        data-testid="how-it-works"
        className="rounded-xl border border-border/80 bg-muted/25 px-4 py-4 sm:px-5"
      >
        <h2
          id="how-it-works-heading"
          className="text-xs font-semibold tracking-wide text-muted-foreground"
        >
          {t.howItWorksTitle}
        </h2>
        <ol className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3 sm:gap-5">
          {t.howItWorksSteps.map((step, index) => (
            <li
              key={step.title}
              className="flex items-start gap-2.5 sm:flex-col sm:gap-1.5"
            >
              <span
                aria-hidden="true"
                className="inline-flex size-5 shrink-0 items-center justify-center rounded-full border border-border bg-background font-mono text-xs font-semibold text-foreground tabular-nums"
              >
                {index + 1}
              </span>
              <div className="flex min-w-0 flex-col gap-0.5">
                <p className="text-xs font-medium text-foreground">
                  {step.title}
                </p>
                <p className="text-xs leading-relaxed text-muted-foreground text-pretty">
                  {step.description}
                </p>
              </div>
            </li>
          ))}
        </ol>
      </section>
    </div>
  )
}
