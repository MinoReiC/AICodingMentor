import ast
import textwrap
from ai_engine.services.analysis.analyzers.base import BaseAnalyzer

from ai_engine.schemas.code_analysis import (
    CodeDiagnostic,
    CodeFileAnalysis,
    CodeLocation,
    CodeSymbol,
    ImportReference,
    SupportedLanguage,
)

FUNCTION_NODES = (ast.FunctionDef, ast.AsyncFunctionDef)
TERMINATORS = (ast.Return, ast.Raise, ast.Break, ast.Continue)


class PythonAnalyzer(BaseAnalyzer):
    """Phân tích tĩnh một đoạn mã Python bằng AST (không chạy mã)."""

    @property
    def language(self) -> SupportedLanguage:
        return "python"
    def analyze(
        self,
        code: str,
        relative_path: str | None = None,
        line_offset: int = 1,
    ) -> CodeFileAnalysis:
        self.path = relative_path
        self.shift = line_offset - 1

        limitations = [
            "Phân tích tĩnh trên vùng mã được gửi; chương trình chưa được chạy "
            "và chưa có Execution Trace.",
            "Tên được định nghĩa ngoài vùng mã này không được xét.",
        ]

        if not code.strip():
            return CodeFileAnalysis(
                language="python",
                relative_path=relative_path,
                status="failed",
                summary="Không có mã để phân tích.",
                analysis_limitations=["Mã trống."],
            )

        try:
            tree = ast.parse(textwrap.dedent(code))
        except SyntaxError as exc:
            line = (exc.lineno or 1) + self.shift
            if line_offset > 1:
                limitations.append(
                    "Đoạn mã là vùng cắt từ tệp nên lỗi cú pháp có thể do "
                    "cắt giữa một khối lệnh."
                )
            limitations.append("Không dựng được AST nên bỏ qua phân tích cấu trúc.")
            return CodeFileAnalysis(
                language="python",
                relative_path=relative_path,
                status="partial",
                diagnostics=[
                    CodeDiagnostic(
                        code="syntax-error",
                        message=exc.msg or "Lỗi cú pháp",
                        severity="error",
                        location=self._at_line(line),
                        source="parser",
                    )
                ],
                summary=f"Lỗi cú pháp tại dòng {line}.",
                analysis_limitations=limitations,
            )

        symbols: list[CodeSymbol] = []
        self._collect_symbols(tree, None, "", symbols)

        imports = self._collect_imports(tree)

        diagnostics: list[CodeDiagnostic] = []
        for check in (
            self._check_off_by_one,
            self._check_mutable_defaults,
            self._check_swallowed_exceptions,
            self._check_unreachable,
            self._check_missing_return,
        ):
            diagnostics.extend(check(tree))

        diagnostics.sort(key=lambda d: d.location.start_line if d.location else 0)

        counts = {
            kind: sum(1 for s in symbols if s.kind == kind)
            for kind in ("class", "function", "method")
        }
        summary = (
            f"{counts['class']} lớp, {counts['function']} hàm, "
            f"{counts['method']} phương thức, {len(imports)} import, "
            f"{len(diagnostics)} dấu hiệu bất thường."
        )

        return CodeFileAnalysis(
            language="python",
            relative_path=relative_path,
            status="success",
            symbols=symbols,
            imports=imports,
            diagnostics=diagnostics,
            summary=summary,
            analysis_limitations=limitations,
        )

    # ---------- vị trí ----------

    def _at_line(self, start: int, end: int | None = None) -> CodeLocation:
        return CodeLocation(
            relative_path=self.path,
            start_line=start,
            end_line=end or start,
        )

    def _loc(self, node: ast.AST) -> CodeLocation:
        start = node.lineno + self.shift
        end = (getattr(node, "end_lineno", None) or node.lineno) + self.shift
        return self._at_line(start, end)

    def _diag(
        self, node, code, message, severity="warning", first_line_only=False
    ) -> CodeDiagnostic:
        if first_line_only:
            location = self._at_line(node.lineno + self.shift)
        else:
            location = self._loc(node)
        return CodeDiagnostic(
            code=code,
            message=message,
            severity=severity,
            location=location,
            source="static_analysis",
        )

    # ---------- symbol & import ----------

    def _collect_symbols(self, node, scope, prefix, out) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                qualified = f"{prefix}{child.name}"
                out.append(CodeSymbol(
                    name=child.name, kind="class", qualified_name=qualified,
                    parent_symbol=scope, location=self._loc(child),
                ))
                self._collect_symbols(child, qualified, qualified + ".", out)

            elif isinstance(child, FUNCTION_NODES):
                qualified = f"{prefix}{child.name}"
                kind = "method" if isinstance(node, ast.ClassDef) else "function"
                out.append(CodeSymbol(
                    name=child.name, kind=kind, qualified_name=qualified,
                    parent_symbol=scope,
                    signature=f"{child.name}({ast.unparse(child.args)})",
                    location=self._loc(child),
                ))
                args = child.args
                for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs]:
                    out.append(CodeSymbol(
                        name=arg.arg, kind="parameter",
                        qualified_name=f"{qualified}.{arg.arg}",
                        parent_symbol=qualified, location=self._loc(arg),
                    ))
                self._collect_symbols(child, qualified, qualified + ".", out)

            else:
                if isinstance(child, (ast.Assign, ast.AnnAssign)):
                    targets = (
                        child.targets if isinstance(child, ast.Assign)
                        else [child.target]
                    )
                    for target in targets:
                        if isinstance(target, ast.Name) and not any(
                            s.name == target.id and s.parent_symbol == scope
                            and s.kind == "variable"
                            for s in out
                        ):
                            out.append(CodeSymbol(
                                name=target.id, kind="variable",
                                qualified_name=f"{prefix}{target.id}",
                                parent_symbol=scope, location=self._loc(child),
                            ))
                self._collect_symbols(child, scope, prefix, out)

    def _collect_imports(self, tree) -> list[ImportReference]:
        imports = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append(ImportReference(
                        module=alias.name, alias=alias.asname,
                        location=self._loc(node),
                    ))
            elif isinstance(node, ast.ImportFrom):
                imports.append(ImportReference(
                    module="." * node.level + (node.module or ""),
                    imported_names=[a.name for a in node.names],
                    is_relative=node.level > 0,
                    location=self._loc(node),
                ))
        return imports

    # ---------- dấu hiệu bất thường ----------

    def _check_off_by_one(self, tree):
        """for i in range(... len(x) + 1): ... x[i] -> IndexError ở vòng cuối."""
        for node in ast.walk(tree):
            if not (
                isinstance(node, ast.For)
                and isinstance(node.target, ast.Name)
                and isinstance(node.iter, ast.Call)
                and isinstance(node.iter.func, ast.Name)
                and node.iter.func.id == "range"
            ):
                continue

            goes_past_end = False
            for arg in node.iter.args:
                if isinstance(arg, ast.BinOp) and isinstance(arg.op, ast.Add):
                    sides = (arg.left, arg.right)
                    has_len = any(
                        isinstance(s, ast.Call)
                        and isinstance(s.func, ast.Name)
                        and s.func.id == "len"
                        for s in sides
                    )
                    has_plus = any(
                        isinstance(s, ast.Constant)
                        and isinstance(s.value, int)
                        and s.value >= 1
                        for s in sides
                    )
                    goes_past_end = goes_past_end or (has_len and has_plus)

            if not goes_past_end:
                continue

            index = node.target.id
            for inner in ast.walk(node):
                if (
                    isinstance(inner, ast.Subscript)
                    and isinstance(inner.slice, ast.Name)
                    and inner.slice.id == index
                ):
                    yield self._diag(
                        inner,
                        "off-by-one-range",
                        f"Vòng lặp chạy tới len(...) + 1 nhưng '{index}' được dùng "
                        "làm chỉ số: vòng cuối có thể gây IndexError.",
                    )
                    break

    def _check_mutable_defaults(self, tree):
        for node in ast.walk(tree):
            if not isinstance(node, FUNCTION_NODES):
                continue
            defaults = [*node.args.defaults, *node.args.kw_defaults]
            for default in defaults:
                if default is None:
                    continue
                is_literal = isinstance(default, (ast.List, ast.Dict, ast.Set))
                is_ctor = (
                    isinstance(default, ast.Call)
                    and isinstance(default.func, ast.Name)
                    and default.func.id in {"list", "dict", "set"}
                )
                if is_literal or is_ctor:
                    yield self._diag(
                        default,
                        "mutable-default-arg",
                        f"Hàm '{node.name}' dùng giá trị mặc định có thể thay đổi "
                        "(list/dict/set); giá trị này bị dùng chung giữa các lần gọi.",
                    )

    def _check_swallowed_exceptions(self, tree):
        for node in ast.walk(tree):
            if not isinstance(node, ast.ExceptHandler):
                continue
            only_pass = all(
                isinstance(s, ast.Pass)
                or (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))
                for s in node.body
            )
            if only_pass:
                yield self._diag(
                    node,
                    "swallowed-exception",
                    "Khối except không xử lý gì (nuốt lỗi), lỗi thật có thể bị che.",
                )
            elif node.type is None:
                yield self._diag(
                    node,
                    "bare-except",
                    "except không chỉ rõ loại lỗi, có thể bắt cả lỗi không mong muốn.",
                    severity="info",
                )

    def _check_unreachable(self, tree):
        for node in ast.walk(tree):
            for field in ("body", "orelse", "finalbody"):
                stmts = getattr(node, field, None)
                if not isinstance(stmts, list):
                    continue
                for index, stmt in enumerate(stmts[:-1]):
                    if isinstance(stmt, TERMINATORS):
                        yield self._diag(
                            stmts[index + 1],
                            "unreachable-code",
                            "Lệnh này nằm sau return/raise/break/continue nên "
                            "không bao giờ được chạy.",
                        )
                        break

    def _check_missing_return(self, tree):
        """Hàm có 'return giá_trị' nhưng đường đi cuối có thể rơi ra ngoài (trả None)."""
        for func in ast.walk(tree):
            if not isinstance(func, FUNCTION_NODES):
                continue

            returns, has_yield = [], False
            stack = list(func.body)
            while stack:  # không đi vào hàm lồng nhau
                n = stack.pop()
                if isinstance(n, FUNCTION_NODES + (ast.ClassDef, ast.Lambda)):
                    continue
                if isinstance(n, ast.Return):
                    returns.append(n)
                if isinstance(n, (ast.Yield, ast.YieldFrom)):
                    has_yield = True
                stack.extend(ast.iter_child_nodes(n))

            has_value = any(
                r.value is not None
                and not (isinstance(r.value, ast.Constant) and r.value.value is None)
                for r in returns
            )
            if has_yield or not has_value:
                continue

            last = func.body[-1]
            falls_through = (
                isinstance(last, (ast.For, ast.AsyncFor, ast.Expr, ast.Assign,
                                  ast.AugAssign, ast.Pass))
                or (isinstance(last, ast.If) and not last.orelse)
                or (isinstance(last, ast.While) and not (
                    isinstance(last.test, ast.Constant) and last.test.value is True))
            )
            if falls_through:
                yield self._diag(
                    func,
                    "missing-return-path",
                    f"Hàm '{func.name}' có return giá trị ở một nhánh, nhưng nếu "
                    "không nhánh nào đúng thì hàm tự kết thúc và trả về None.",
                    first_line_only=True,
                )


def analyze_code(
    language: str,
    code: str,
    relative_path: str | None = None,
    line_offset: int = 1,
) -> CodeFileAnalysis | None:
    if language == "python":
        return PythonAnalyzer().analyze(code, relative_path, line_offset)

    if language in {"java", "cpp", "javascript"}:
        return CodeFileAnalysis(
            language=language,
            relative_path=relative_path,
            status="unsupported",
            analysis_limitations=[f"Chưa có bộ phân tích AST cho '{language}'."],
        )

    return None