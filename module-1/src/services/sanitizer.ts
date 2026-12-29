export const MAX_TERMINAL_LOG_LINES = 50;
export const MAX_TERMINAL_LOG_CHARS = 4_000;

const ANSI_OSC_REGEX = /\u001b\][^\u0007\u001b]*(?:\u0007|\u001b\\)/g;
const ANSI_CSI_REGEX =
  /[\u001b\u009b][[()#;?]*(?:[0-9]{1,4}(?:;[0-9]{0,4})*)?[0-9A-ORZcf-nqry=><~]/g;

const BEARER_TOKEN_REGEX = /\b(Bearer\s+)[A-Za-z0-9\-._~+/]+=*/gi;
const KNOWN_API_KEY_REGEX =
  /\b(?:gsk_[A-Za-z0-9_-]{10,}|sk-[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z\-_]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|glpat-[A-Za-z0-9\-_]{20,}|AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{10,})\b/g;
const DB_CONNECTION_STRING_REGEX =
  /\b(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|rediss|amqp|mssql):\/\/[^\s'"`<>]+/gi;
const ENV_SECRET_REGEX =
  /(\b[A-Z0-9_]*(?:PASSWORD|PASSWD|SECRET|API_KEY|APIKEY|ACCESS_TOKEN|AUTH_TOKEN|REFRESH_TOKEN|PRIVATE_KEY|TOKEN|CREDENTIAL)[A-Z0-9_]*\s*[:=]\s*)(?:"[^"\r\n]*"|'[^'\r\n]*'|[^\s,;'"\r\n]+)/gi;

const LOG_START_OR_FRAME_REGEX =
  /^(?:Traceback \(most recent call last\):|\s*File\s+"[^"]+",\s+line\s+\d+|\s*at\s+[A-Za-z0-9_.$<>]+\([^)]+:\d+(?::\d+)?\)|\s*at\s+.*:\d+:\d+|Caused by:|Exception in thread\b|[A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Warning):\s+.+|.+:\d+:\d+:\s*(?:fatal\s+)?error:\s+.+|.*\berror\s+C\d+:|.*\bundefined reference to\b|.*\bSegmentation fault\b|npm ERR!|FAIL\s+|AssertionError\b)/;

const LOG_CONTINUATION_REGEX =
  /^(?:\s+|\.\.\.\s+\d+\s+more\b|\^+|~+|\s*\|)/;

export function redactSecrets(text: string): string {
  return text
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

  cleaned = redactSecrets(cleaned);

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

/**
 * Splits a single-box user submission into a natural-language question (`message`)
 * and an optional sanitized `terminalLog` when traceback/compiler errors are detected.
 */
export function splitMessageAndTerminalLog(rawInput: string): {
  message: string;
  terminalLog: string | null;
} {
  const trimmed = rawInput.trim();
  if (!trimmed) {
    return { message: '', terminalLog: null };
  }

  const lines = trimmed.split(/\r?\n/);
  const hasAnsi = ANSI_OSC_REGEX.test(trimmed) || ANSI_CSI_REGEX.test(trimmed);
  ANSI_OSC_REGEX.lastIndex = 0;
  ANSI_CSI_REGEX.lastIndex = 0;

  const firstLogIdx = lines.findIndex((line) => LOG_START_OR_FRAME_REGEX.test(line.trimEnd()));
  if (firstLogIdx === -1 && !hasAnsi) {
    return { message: redactSecrets(trimmed), terminalLog: null };
  }

  if (firstLogIdx === -1 && hasAnsi) {
    return {
      message: 'Phân tích lỗi từ terminal log và đoạn mã hiện tại.',
      terminalLog: sanitizeTerminalLog(trimmed),
    };
  }

  const proseLines: string[] = lines.slice(0, firstLogIdx);
  const logLines: string[] = [];
  let inLogBlock = true;
  for (let i = firstLogIdx; i < lines.length; i++) {
    const line = lines[i];
    if (inLogBlock) {
      const prevBlank = i > firstLogIdx && lines[i - 1].trim() === '';
      if (
        prevBlank &&
        line.trim().length > 0 &&
        !LOG_START_OR_FRAME_REGEX.test(line.trimEnd()) &&
        !LOG_CONTINUATION_REGEX.test(line)
      ) {
        inLogBlock = false;
        proseLines.push(line);
      } else {
        logLines.push(line);
      }
    } else {
      proseLines.push(line);
    }
  }

  const terminalLog = sanitizeTerminalLog(logLines.join('\n'));
  const prose = redactSecrets(proseLines.join('\n').trim());
  return {
    message: prose || 'Phân tích lỗi từ terminal log và đoạn mã hiện tại.',
    terminalLog,
  };
}
