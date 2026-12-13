import ast
import textwrap
from dataclasses import dataclass, replace

from .evidence import collect_evidence
from .models import AnalysisRequest, AnalysisResult, Assignment, Finding

MAX_AST_NODES = 8_000
MAX_REPORTED = 100
SEQUENCES = {"list", "tuple", "str", "bytes"}


@dataclass(frozen=True)
class Fact:
    kind: str
    integer: int | None = None
    length: int | None = None


State = dict[str, Fact]


class Flow:
    def __init__(self, offset: int, tree: ast.Module):
        self.offset = offset
        self.findings: list[Finding] = []
        self.assignments: list[Assignment] = []
        self.limits: set[str] = set()
        # Shadowing anywhere makes it safer to skip builtin-specific inferences in the excerpt.
        self.builtin_len = not any(
            (isinstance(node, ast.Name) and node.id == "len" and isinstance(node.ctx, (ast.Store, ast.Del)))
            or (isinstance(node, ast.arg) and node.arg == "len")
            or (isinstance(node, ast.alias) and (node.asname or node.name.split(".")[0]) == "len")
            or (isinstance(node, ast.alias) and node.name == "*")
            or (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.ExceptHandler))
                and node.name == "len")
            or (isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name == "len")
            or (isinstance(node, ast.MatchMapping) and node.rest == "len")
            for node in ast.walk(tree)
        )

    def _len_call(self, node: ast.AST) -> bool:
        return (self.builtin_len and isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "len" and len(node.args) == 1 and not node.keywords
                and not isinstance(node.args[0], ast.Starred))

    def _value(self, node: ast.AST | None, state: State) -> Fact | None:
        if isinstance(node, ast.Name):
            return state.get(node.id)
        if isinstance(node, ast.Constant):
            value = node.value
            if type(value) in {int, bool}:
                return Fact(type(value).__name__, integer=int(value))
            if isinstance(value, (str, bytes)):
                return Fact(type(value).__name__, length=len(value))
            return Fact(type(value).__name__)
        if isinstance(node, (ast.List, ast.Tuple)):
            length = None if any(isinstance(item, ast.Starred) for item in node.elts) else len(node.elts)
            return Fact("list" if isinstance(node, ast.List) else "tuple", length=length)
        if isinstance(node, ast.Dict):
            return Fact("dict")
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            operand = self._value(node.operand, state)
            if operand and operand.integer is not None:
                return Fact("int", integer=-operand.integer if isinstance(node.op, ast.USub) else operand.integer)
        if self._len_call(node):
            arg = self._value(node.args[0], state)
            return Fact("int", integer=arg.length if arg else None)
        return None

    def _report(self, node, rule, error_type, message, *, possible=False):
        if len(self.findings) >= MAX_REPORTED:
            self.limits.add("REPORT_LIMIT")
            return
        self.findings.append(Finding(
            rule=rule, error_type=error_type, line=node.lineno + self.offset,
            message=message, assessment="possible" if possible else "static",
        ))

    @staticmethod
    def _forget_lists(state: State) -> None:
        for name, fact in state.items():
            if fact.kind == "list":
                state[name] = replace(fact, length=None)

    def _inspect(self, node: ast.AST | None, state: State) -> None:
        if node is None:
            return
        if isinstance(node, (ast.Lambda, ast.comprehension, ast.ListComp, ast.SetComp,
                             ast.DictComp, ast.GeneratorExp, ast.NamedExpr, ast.BoolOp, ast.IfExp,
                             ast.Compare, ast.Await, ast.Yield, ast.YieldFrom)):
            self.limits.add("UNMODELED_EXPRESSION")
            # Unknown side effects or conditional evaluation can invalidate facts.
            state.clear()
            return
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.expr, ast.keyword)):
                self._inspect(child, state)

        if isinstance(node, ast.Call) and not self._len_call(node):
            self.limits.add("CALL_EFFECTS_UNKNOWN")
            # A call could mutate aliases or rebind globals.
            state.clear()
        elif isinstance(node, ast.Subscript) and not isinstance(node.slice, ast.Slice):
            base, index = self._value(node.value, state), self._value(node.slice, state)
            if not isinstance(node.ctx, ast.Load) and (not base or base.kind != "list"):
                return
            if (base and base.kind in SEQUENCES and base.length is not None and index
                    and index.integer is not None and not -base.length <= index.integer < base.length):
                index_label = f"Index {index.integer}" if abs(index.integer) < 10**12 else "The integer index"
                self._report(node, "INDEX_OUT_OF_BOUNDS", "IndexError",
                             f"{index_label} is outside the inferred sequence length {base.length}.")
            elif (self._len_call(node.slice) and isinstance(node.value, ast.Name)
                  and isinstance(node.slice.args[0], ast.Name) and node.value.id == node.slice.args[0].id
                  and (base is None or base.kind in SEQUENCES)):
                self._report(node, "INDEX_EQUALS_LENGTH", "IndexError",
                             "An index equal to len(sequence) is past the last item for a built-in sequence.",
                             possible=base is None)
        elif isinstance(node, ast.Attribute):
            base = self._value(node.value, state)
            if base and base.kind == "NoneType":
                self._report(node, "ATTRIBUTE_ON_NONE", "AttributeError",
                             "The attribute is accessed on a value inferred to be None.")
        elif isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)):
            left, right = self._value(node.left, state), self._value(node.right, state)
            if (right and right.integer == 0
                    and (left is None or left.kind in {"int", "bool", "float", "complex"})):
                self._report(node, "ZERO_DIVISOR", "ZeroDivisionError",
                             "The divisor is inferred to be zero.", possible=left is None)

    def _assign(self, target: ast.AST, fact: Fact | None, state: State) -> None:
        if not isinstance(target, ast.Name):
            self._inspect(target, state)
            if isinstance(target, ast.Subscript):
                self._forget_lists(state)
            elif isinstance(target, (ast.Tuple, ast.List)):
                for item in ast.walk(target):
                    if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store):
                        state.pop(item.id, None)
                self.limits.add("UNMODELED_ASSIGNMENT")
            else:
                state.clear()
            return
        if fact is None:
            state.pop(target.id, None)
        else:
            state[target.id] = fact
        if len(self.assignments) < MAX_REPORTED:
            # Keep huge literals out of the result and avoid serializing arbitrary code snippets.
            integer = fact.integer if fact and fact.integer is not None and abs(fact.integer) < 10**12 else None
            self.assignments.append(Assignment(
                name=target.id, line=target.lineno + self.offset,
                inferred_type=fact.kind if fact else "unknown", integer=integer,
                length=fact.length if fact else None,
            ))
        else:
            self.limits.add("REPORT_LIMIT")

    def block(self, statements: list[ast.stmt], state: State) -> State | None:
        for node in statements:
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                self._inspect(node.value, state)
                if node.value is not None:
                    fact = self._value(node.value, state)
                    for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                        self._assign(target, fact, state)
            elif isinstance(node, ast.If):
                self._inspect(node.test, state)
                if isinstance(node.test, ast.Constant):
                    joined = self.block(node.body if node.test.value else node.orelse, state)
                else:
                    yes = self.block(node.body, state.copy())
                    no = self.block(node.orelse, state.copy())
                    joined = no if yes is None else yes if no is None else {
                        name: fact for name, fact in yes.items() if no.get(name) == fact
                    }
                if joined is None:
                    return None
                state = joined
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                self.limits.add("NO_INTERPROCEDURAL_FLOW")
                self.block(node.body, {})
                state.clear()
            elif isinstance(node, (ast.Return, ast.Raise)):
                self._inspect(node.value if isinstance(node, ast.Return) else node.exc, state)
                return None
            elif isinstance(node, ast.Expr):
                self._inspect(node.value, state)
            elif isinstance(node, ast.Pass):
                continue
            else:
                self.limits.add("UNMODELED_CONTROL_OR_STATEMENT")
                state.clear()
                for field in ("body", "orelse", "finalbody"):
                    nested = getattr(node, field, None)
                    if isinstance(nested, list):
                        self.block(nested, {})
                for handler in getattr(node, "handlers", []):
                    self.block(handler.body, {})
                for case in getattr(node, "cases", []):
                    self.block(case.body, {})
        return state


def analyze(request: AnalysisRequest) -> AnalysisResult:
    context = request.code_context
    evidence = collect_evidence(request)
    offset = context.start_line - 1
    content = context.content.replace("\r\n", "\n").replace("\r", "\n")
    actual_end = offset + max(1, len(content.split("\n")) - int(content.endswith("\n")))
    limits = {"STATIC_ANALYSIS_ONLY"}
    if context.start_line > 1:
        limits.add("CODE_EXCERPT")
    if actual_end != context.end_line:
        limits.add("LINE_RANGE_MISMATCH")
    for item in evidence:
        if item.path and item.path != context.relative_path:
            limits.add("EVIDENCE_IN_ANOTHER_FILE")
        elif item.line is not None and not context.start_line <= item.line <= min(actual_end, context.end_line):
            limits.add("EVIDENCE_OUTSIDE_EXCERPT")

    result = AnalysisResult(
        request_id=request.request_id, relative_path=context.relative_path, status="ok",
        findings=[], evidence=evidence, data_flow=[], analysis_limits=[],
    )
    tree = None
    if not content.strip():
        limits.add("EMPTY_CODE")
    else:
        try:
            tree = ast.parse(textwrap.dedent(content), filename=context.relative_path)
        except SyntaxError as error:
            limits.add("CODE_MAY_BE_INCOMPLETE")
            result.status = "syntax_error"
            if error.lineno:
                result.findings.append(Finding(
                    rule="PYTHON_PARSE_ERROR", error_type="SyntaxError",
                    line=min(offset + error.lineno, 10_000_000), message=error.msg, assessment="static",
                ))
        except (RecursionError, ValueError):
            limits.add("AST_PARSE_LIMIT")
    if tree is not None:
        if sum(1 for _ in ast.walk(tree)) > MAX_AST_NODES or actual_end > 10_000_000:
            limits.add("AST_SIZE_LIMIT")
        else:
            flow = Flow(offset, tree)
            try:
                flow.block(tree.body, {})
            except RecursionError:
                limits.add("AST_FLOW_DEPTH_LIMIT")
            result.findings = sorted(flow.findings, key=lambda finding: finding.line)
            result.data_flow = sorted(flow.assignments, key=lambda assignment: assignment.line)
            limits.update(flow.limits)

    for finding in result.findings:
        for item in evidence:
            if (item.path != context.relative_path or item.line != finding.line
                    or not context.start_line <= finding.line <= min(actual_end, context.end_line)):
                continue
            if item.error_type == finding.error_type or item.error_type is None:
                finding.evidence_ids.append(item.id)
            if item.error_type == finding.error_type:
                finding.assessment = "corroborated"
    if any(item.error_type for item in evidence) and not any(
        finding.assessment == "corroborated" for finding in result.findings
    ):
        limits.add("RUNTIME_CAUSE_UNRESOLVED")
    if result.status == "ok" and limits != {"STATIC_ANALYSIS_ONLY"}:
        result.status = "partial"
    result.analysis_limits = sorted(limits)
    return result
