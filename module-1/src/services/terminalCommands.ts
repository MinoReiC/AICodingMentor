const SAFE_DIAGNOSTIC_COMMAND =
  /^(?:uv run (?:pytest|python -m pytest)|python -m pytest|pytest|npm (?:test|run (?:test|build|typecheck|lint))|pnpm (?:test|run (?:test|build|typecheck|lint))|yarn (?:test|run (?:test|build|typecheck|lint))|npx tsc --noEmit|git (?:diff --check|status --short)|go test|cargo test|dotnet test|mvn test|gradle test)(?: [A-Za-z0-9_./:=,+-]+)*$/;

export const MAX_TERMINAL_ROUNDS = 2;

export function isSafeDiagnosticCommand(command: string): boolean {
  const normalized = command.trim();
  return normalized.length <= 240 && SAFE_DIAGNOSTIC_COMMAND.test(normalized);
}
