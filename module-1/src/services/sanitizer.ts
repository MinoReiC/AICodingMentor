export const MAX_TERMINAL_LOG_LINES = 50;
export const MAX_TERMINAL_LOG_CHARS = 4_000;

const ANSI_OSC_REGEX = /\u001b\][^\u0007\u001b]*(?:\u0007|\u001b\\)/g;
const ANSI_CSI_REGEX =
  /[\u001b\u009b][[()#;?]*(?:[0-9]{1,4}(?:;[0-9]{0,4})*)?[0-9A-ORZcf-nqry=><~]/g;

const BEARER_TOKEN_REGEX = /\b(Bearer\s+)[A-Za-z0-9\-._~+/]+=*/gi;
const KNOWN_API_KEY_REGEX =
  /\b(?:sk-[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z\-_]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|glpat-[A-Za-z0-9\-_]{20,}|AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{10,})\b/g;
const DB_CONNECTION_STRING_REGEX =
  /\b(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|rediss|amqp|mssql):\/\/[^\s'"`<>]+/gi;
const ENV_SECRET_REGEX =
  /(\b[A-Z0-9_]*(?:PASSWORD|PASSWD|SECRET|API_KEY|APIKEY|ACCESS_TOKEN|AUTH_TOKEN|REFRESH_TOKEN|PRIVATE_KEY|TOKEN|CREDENTIAL)[A-Z0-9_]*\s*[:=]\s*)(?:"[^"\r\n]*"|'[^'\r\n]*'|[^\s,;'"\r\n]+)/gi;

export function redactSensitiveText(rawText: string): string {
  return rawText
    .replace(DB_CONNECTION_STRING_REGEX, '[REDACTED]')
    .replace(BEARER_TOKEN_REGEX, '$1[REDACTED]')
    .replace(KNOWN_API_KEY_REGEX, '[REDACTED]')
    .replace(ENV_SECRET_REGEX, '$1[REDACTED]');
}

/**
 * Strips ANSI escape sequences, redacts sensitive tokens/secrets/DB URIs,
 * and caps the terminal log to the last 50 lines and 4,000 characters.
 */
export function sanitizeTerminalLog(rawLog: string | null | undefined): string | null {
  if (typeof rawLog !== 'string') {
    return null;
  }

  let cleaned = rawLog
    .replace(ANSI_OSC_REGEX, '')
    .replace(ANSI_CSI_REGEX, '')
    .trim();

  if (!cleaned) {
    return null;
  }

  cleaned = redactSensitiveText(cleaned);

  const lines = cleaned.split(/\r?\n/);
  const tailLines =
    lines.length > MAX_TERMINAL_LOG_LINES
      ? lines.slice(-MAX_TERMINAL_LOG_LINES)
      : lines;

  let truncated = tailLines.join('\n').trim();
  if (!truncated) {
    return null;
  }

  if (truncated.length > MAX_TERMINAL_LOG_CHARS) {
    truncated = truncated.slice(-MAX_TERMINAL_LOG_CHARS);
  }

  return truncated;
}
