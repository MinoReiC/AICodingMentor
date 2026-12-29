export interface DapVariableInput {
  name?: unknown;
  value?: unknown;
  type?: unknown;
}

export interface CompactDebugRuntimeState {
  session_name: string;
  session_type?: string;
  stopped_reason?: string;
  file_path?: string;
  line?: number;
  frame_name?: string;
  stack_frames?: Array<{ name: string; file: string; line: number }>;
  variables: Record<string, string>;
  captured_at?: string;
}

const SENSITIVE_VAR_NAME_RE =
  /password|passwd|pwd|secret|token|api[_-]?key|apikey|credential|auth|bearer|private[_-]?key/i;

const MAX_DEBUG_STATE_BYTES = 3072;

export function formatDapVariables(
  rawVariables: DapVariableInput[],
  redactFn: (input: string) => string,
  maxVariables: number = 20
): Record<string, string> {
  const result: Record<string, string> = {};
  if (!Array.isArray(rawVariables)) {
    return result;
  }

  for (const item of rawVariables) {
    if (Object.keys(result).length >= maxVariables) {
      break;
    }
    const name = String(item?.name ?? '').trim();
    if (!name || name.startsWith('__') && name.endsWith('__')) {
      continue;
    }

    if (SENSITIVE_VAR_NAME_RE.test(name)) {
      result[name.slice(0, 64)] = '[REDACTED]';
      continue;
    }

    const rawVal = redactFn(String(item?.value ?? '')).replace(/\s+/g, ' ').trim();
    const truncatedVal = rawVal.length > 160 ? `${rawVal.slice(0, 157)}...` : rawVal;
    const typeName = String(item?.type ?? '').trim().slice(0, 40);
    result[name.slice(0, 64)] = typeName ? `${truncatedVal} (${typeName})` : truncatedVal;
  }

  return result;
}

export function capDebugRuntimeState(
  snapshot: CompactDebugRuntimeState,
  maxBytes: number = MAX_DEBUG_STATE_BYTES
): CompactDebugRuntimeState {
  const cloned: CompactDebugRuntimeState = {
    ...snapshot,
    stack_frames: Array.isArray(snapshot.stack_frames)
      ? snapshot.stack_frames.slice(0, 5)
      : undefined,
    variables: { ...(snapshot.variables || {}) },
  };

  let serialized = Buffer.byteLength(JSON.stringify(cloned), 'utf8');
  if (serialized <= maxBytes) {
    return cloned;
  }

  const varKeys = Object.keys(cloned.variables);
  while (serialized > maxBytes && varKeys.length > 1) {
    const popped = varKeys.pop();
    if (popped) {
      delete cloned.variables[popped];
    }
    serialized = Buffer.byteLength(JSON.stringify(cloned), 'utf8');
  }

  if (serialized > maxBytes && Array.isArray(cloned.stack_frames) && cloned.stack_frames.length > 1) {
    cloned.stack_frames = cloned.stack_frames.slice(0, 1);
  }

  return cloned;
}
