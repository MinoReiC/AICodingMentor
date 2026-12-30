# Evidence-Based General Debugging Methodology

## Separating Observed Evidence from Hypotheses
Always distinguish directly observed evidence (compiler diagnostics, exact traceback frames, line numbers, variable definitions in the snippet) from hypotheses about unseen code or runtime inputs. Never claim a program ran successfully or report runtime variable values unless execution output was explicitly provided in the request.

## Traceback Reading and Line Offset Mapping
Read stack traces systematically to locate both the failure site (where the exception is thrown) and the origin (where bad data, `null`/`None`, or wrong loop bounds entered). When a code snippet starts at `line_offset` (1-based), map snippet line `k` to file line `line_offset + k - 1`. Only state absolute file line numbers when `line_offset` and `relative_path` match the evidence.

## Prioritizing Multiple Errors
When code contains multiple issues, classify each by evidence (`SYNTAX`, `COMPILATION`, `RUNTIME`, `LOGIC`, `INTEGRATION`, `QUALITY`). Prioritize syntax/compilation errors and blocking runtime exceptions first, and clearly mark downstream errors that would trigger after fixing the primary blocker.

## Boundary Cases and Minimal Reproduction
Most logic and runtime bugs appear at boundary inputs: empty collections (`[]`, `""`, `{}`), single-element collections, `0` or negative numbers, `null`/`None`/`undefined`, maximum bounds, and malformed input formats. Design the smallest reproducible test case before editing code, apply a minimal targeted fix, and verify both the failing case and edge cases.
