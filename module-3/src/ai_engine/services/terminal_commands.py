import re


MAX_TERMINAL_ROUNDS = 2
MAX_DIAGNOSTIC_COMMAND_LENGTH = 240

_SAFE_DIAGNOSTIC_COMMAND = re.compile(
    r"^(?:"
    r"uv run (?:pytest|python -m pytest)|"
    r"python -m pytest|pytest|"
    r"npm (?:test|run (?:test|build|typecheck|lint))|"
    r"pnpm (?:test|run (?:test|build|typecheck|lint))|"
    r"yarn (?:test|run (?:test|build|typecheck|lint))|"
    r"npx tsc --noEmit|"
    r"git (?:diff --check|status --short)|"
    r"go test|cargo test|dotnet test|mvn test|gradle test"
    r")(?: [A-Za-z0-9_./:=,+-]+)*$"
)


def is_safe_diagnostic_command(command: str) -> bool:
    normalized = command.strip()
    return (
        len(normalized) <= MAX_DIAGNOSTIC_COMMAND_LENGTH
        and _SAFE_DIAGNOSTIC_COMMAND.fullmatch(normalized) is not None
    )
