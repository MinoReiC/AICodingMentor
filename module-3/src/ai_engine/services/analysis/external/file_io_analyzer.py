
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field
from tree_sitter import Node
from tree_sitter_language_pack import Pack

from ai_engine.schemas.code_analysis import CodeLocation


FileIOOperationType = Literal[
    "open_read",
    "open_write",
    "read",
    "write",
    "close",
    "unknown",
]


class FileIOOperation(BaseModel):
    """A file input/output operation detected in source code."""

    operation: FileIOOperationType
    api: str
    path: str | None = None
    mode: str | None = None
    location: CodeLocation


class FileIOAnalysisResult(BaseModel):
    """File I/O analysis result for one source file."""

    language: str
    operations: list[FileIOOperation] = Field(default_factory=list)

    @property
    def has_file_io(self) -> bool:
        return bool(self.operations)


class FileIOAnalyzer:
    """Detect common file I/O operations using Tree-sitter."""

    SUPPORTED_LANGUAGES = {"python", "java", "cpp", "javascript"}

    PYTHON_READ_METHODS = {
        "read",
        "readline",
        "readlines",
        "read_text",
        "read_bytes",
    }

    PYTHON_WRITE_METHODS = {
        "write",
        "writelines",
        "write_text",
        "write_bytes",
    }

    JAVA_READ_TYPES = {
        "FileInputStream",
        "FileReader",
        "BufferedReader",
        "BufferedInputStream",
        "Scanner",
    }

    JAVA_WRITE_TYPES = {
        "FileOutputStream",
        "FileWriter",
        "BufferedWriter",
        "BufferedOutputStream",
        "PrintWriter",
    }

    JS_READ_METHODS = {
        "readFile",
        "readFileSync",
        "createReadStream",
    }

    JS_WRITE_METHODS = {
        "writeFile",
        "writeFileSync",
        "appendFile",
        "appendFileSync",
        "createWriteStream",
    }

    def __init__(self, language: str) -> None:
        if language not in self.SUPPORTED_LANGUAGES:
            raise ValueError(f"Unsupported language: {language}")

        self.language = language

    def analyze(
        self,
        code: str,
        relative_path: str | None = None,
        line_offset: int = 1,
    ) -> FileIOAnalysisResult:
        if line_offset < 1:
            raise ValueError("line_offset must be >= 1")

        if not code.strip():
            return FileIOAnalysisResult(language=self.language)

        parser = Pack.default().parser(self.language)
        tree = parser.parse(code.encode("utf-8"))

        if self.language == "python":
            operations = self._analyze_python(
                tree.root_node, relative_path, line_offset
            )
        elif self.language == "java":
            operations = self._analyze_java(
                tree.root_node, relative_path, line_offset
            )
        elif self.language == "cpp":
            operations = self._analyze_cpp(
                tree.root_node, relative_path, line_offset
            )
        else:
            operations = self._analyze_javascript(
                tree.root_node, relative_path, line_offset
            )

        operations.sort(
            key=lambda item: (
                item.location.start_line,
                item.location.start_column,
            )
        )

        return FileIOAnalysisResult(
            language=self.language,
            operations=operations,
        )

    @staticmethod
    def _text(node: Node) -> str:
        return node.text.decode("utf-8", errors="replace").strip()

    @staticmethod
    def _location(
        node: Node,
        relative_path: str | None,
        line_offset: int,
    ) -> CodeLocation:
        return CodeLocation(
            relative_path=relative_path,
            start_line=node.start_point.row + line_offset,
            start_column=node.start_point.column,
            end_line=node.end_point.row + line_offset,
            end_column=node.end_point.column,
        )

    def _walk(self, node: Node):
        yield node
        for child in node.children:
            yield from self._walk(child)

    def _make_operation(
        self,
        node: Node,
        operation: FileIOOperationType,
        api: str,
        relative_path: str | None,
        line_offset: int,
        path: str | None = None,
        mode: str | None = None,
    ) -> FileIOOperation:
        return FileIOOperation(
            operation=operation,
            api=api,
            path=path,
            mode=mode,
            location=self._location(
                node, relative_path, line_offset
            ),
        )

    @staticmethod
    def _first_string_argument(text: str) -> str | None:
        match = re.search(r"""(['"])(.*?)\1""", text, re.DOTALL)
        return match.group(2) if match else None

    @staticmethod
    def _string_arguments(text: str) -> list[str]:
        return re.findall(r"""(['"])(.*?)\1""", text, re.DOTALL) and [
            match[1]
            for match in re.finditer(
                r"""(['"])(.*?)\1""", text, re.DOTALL
            )
        ] or []

    @staticmethod
    def _mode_operation(mode: str | None) -> FileIOOperationType:
        if not mode:
            return "unknown"

        if any(flag in mode for flag in ("w", "a", "x", "+")):
            return "open_write"

        if "r" in mode:
            return "open_read"

        return "unknown"

    def _analyze_python(
        self,
        root: Node,
        relative_path: str | None,
        line_offset: int,
    ) -> list[FileIOOperation]:
        results: list[FileIOOperation] = []
        file_handles: set[str] = set()

        # Find file handles introduced by: with open(...) as handle
        for node in self._walk(root):
            if node.type != "with_item":
                continue

            text = self._text(node)
            match = re.search(
                r"""open\s*\(\s*(['"])(.*?)\1\s*(?:,\s*(['"])(.*?)\3)?""",
                text,
            )
            alias_match = re.search(r"\bas\s+([A-Za-z_]\w*)", text)

            if not match:
                continue

            path = match.group(2)
            mode = match.group(4) if match.group(4) else "r"
            operation = self._mode_operation(mode)

            if alias_match:
                file_handles.add(alias_match.group(1))

            results.append(
                self._make_operation(
                    node,
                    operation,
                    "open",
                    relative_path,
                    line_offset,
                    path=path,
                    mode=mode,
                )
            )

        for node in self._walk(root):
            if node.type != "call":
                continue

            text = self._text(node)
            function_node = node.child_by_field_name("function")
            function = self._text(function_node) if function_node else ""

            if function == "open":
                # Already recorded when it belongs to a with_item.
                if any(
                    item.api == "open"
                    and item.location.start_line
                    == node.start_point.row + line_offset
                    for item in results
                ):
                    continue

                path = self._first_string_argument(text)
                strings = self._string_arguments(text)
                mode = strings[1] if len(strings) > 1 else "r"

                results.append(
                    self._make_operation(
                        node,
                        self._mode_operation(mode),
                        "open",
                        relative_path,
                        line_offset,
                        path=path,
                        mode=mode,
                    )
                )
                continue

            if "." not in function:
                continue

            receiver, method = function.rsplit(".", 1)

            if receiver not in file_handles and method not in {
                "read_text",
                "read_bytes",
                "write_text",
                "write_bytes",
            }:
                continue

            if method in self.PYTHON_READ_METHODS:
                operation: FileIOOperationType = "read"
            elif method in self.PYTHON_WRITE_METHODS:
                operation = "write"
            else:
                continue

            results.append(
                self._make_operation(
                    node,
                    operation,
                    method,
                    relative_path,
                    line_offset,
                )
            )

        return results

    def _analyze_java(
        self,
        root: Node,
        relative_path: str | None,
        line_offset: int,
    ) -> list[FileIOOperation]:
        results: list[FileIOOperation] = []
        read_handles: set[str] = set()
        write_handles: set[str] = set()

        for node in self._walk(root):
            if node.type != "object_creation_expression":
                continue

            text = self._text(node)
            type_match = re.search(
                r"new\s+([A-Za-z_]\w*)\s*\(", text
            )
            if not type_match:
                continue

            class_name = type_match.group(1)

            if class_name not in self.JAVA_READ_TYPES | self.JAVA_WRITE_TYPES:
                continue

            path = self._first_string_argument(text)

            operation: FileIOOperationType
            if class_name in self.JAVA_READ_TYPES:
                operation = "open_read"
            else:
                operation = "open_write"

            results.append(
                self._make_operation(
                    node,
                    operation,
                    class_name,
                    relative_path,
                    line_offset,
                    path=path,
                )
            )

        # Associate common stream variables with their declared types.
        for node in self._walk(root):
            if node.type != "variable_declarator":
                continue

            text = self._text(node)
            match = re.match(
                r"([A-Za-z_]\w*)\s*=\s*new\s+([A-Za-z_]\w*)",
                text,
            )
            if not match:
                continue

            variable, class_name = match.groups()

            if class_name in self.JAVA_READ_TYPES:
                read_handles.add(variable)
            elif class_name in self.JAVA_WRITE_TYPES:
                write_handles.add(variable)

        for node in self._walk(root):
            if node.type != "method_invocation":
                continue

            text = self._text(node)
            match = re.match(
                r"([A-Za-z_]\w*)\s*\.\s*([A-Za-z_]\w*)\s*\(",
                text,
            )
            if not match:
                continue

            receiver, method = match.groups()

            if method == "close" and (
                receiver in read_handles or receiver in write_handles
            ):
                operation = "close"
            elif method in {"read", "readLine", "readAllBytes"} and (
                receiver in read_handles
            ):
                operation = "read"
            elif method in {"write", "print", "println"} and (
                receiver in write_handles
            ):
                operation = "write"
            else:
                continue

            results.append(
                self._make_operation(
                    node,
                    operation,
                    method,
                    relative_path,
                    line_offset,
                )
            )

        return results

    def _analyze_cpp(
        self,
        root: Node,
        relative_path: str | None,
        line_offset: int,
    ) -> list[FileIOOperation]:
        results: list[FileIOOperation] = []
        read_handles: set[str] = set()
        write_handles: set[str] = set()
        c_handles: set[str] = set()

        for node in self._walk(root):
            if node.type == "declaration":
                text = self._text(node)

                stream_match = re.search(
                    r"\b(ifstream|ofstream|fstream)\s+([A-Za-z_]\w*)"
                    r"\s*\(\s*(['\"])(.*?)\3",
                    text,
                )

                if stream_match:
                    stream_type, variable, _, path = stream_match.groups()

                    if stream_type == "ifstream":
                        operation = "open_read"
                        read_handles.add(variable)
                    elif stream_type == "ofstream":
                        operation = "open_write"
                        write_handles.add(variable)
                    else:
                        operation = "unknown"
                        read_handles.add(variable)
                        write_handles.add(variable)

                    results.append(
                        self._make_operation(
                            node,
                            operation,
                            stream_type,
                            relative_path,
                            line_offset,
                            path=path,
                        )
                    )

                fopen_match = re.search(
                    r"\b([A-Za-z_]\w*)\s*=\s*fopen\s*\(",
                    text,
                )
                if fopen_match:
                    c_handles.add(fopen_match.group(1))

            if node.type == "call_expression":
                text = self._text(node)

                fopen_match = re.match(
                    r"fopen\s*\(", text
                )
                if fopen_match:
                    strings = self._string_arguments(text)
                    path = strings[0] if strings else None
                    mode = strings[1] if len(strings) > 1 else None

                    results.append(
                        self._make_operation(
                            node,
                            self._mode_operation(mode),
                            "fopen",
                            relative_path,
                            line_offset,
                            path=path,
                            mode=mode,
                        )
                    )
                    continue

                call_match = re.match(
                    r"([A-Za-z_]\w*)\s*\.\s*([A-Za-z_]\w*)\s*\(",
                    text,
                )
                if call_match:
                    receiver, method = call_match.groups()

                    if receiver in read_handles and method in {
                        "read",
                        "get",
                        "getline",
                    }:
                        operation = "read"
                    elif receiver in write_handles and method in {
                        "write",
                        "put",
                    }:
                        operation = "write"
                    else:
                        continue

                    results.append(
                        self._make_operation(
                            node,
                            operation,
                            method,
                            relative_path,
                            line_offset,
                        )
                    )
                    continue

                fclose_match = re.match(
                    r"fclose\s*\(\s*([A-Za-z_]\w*)\s*\)",
                    text,
                )
                if fclose_match and fclose_match.group(1) in c_handles:
                    results.append(
                        self._make_operation(
                            node,
                            "close",
                            "fclose",
                            relative_path,
                            line_offset,
                        )
                    )

        return results

    def _analyze_javascript(
        self,
        root: Node,
        relative_path: str | None,
        line_offset: int,
    ) -> list[FileIOOperation]:
        results: list[FileIOOperation] = []

        for node in self._walk(root):
            if node.type != "call_expression":
                continue

            text = self._text(node)

            match = re.match(
                r"(?:(?:[\w$]+)\s*\.\s*)*"
                r"([\w$]+)\s*\(",
                text,
            )
            if not match:
                continue

            method = match.group(1)

            if method in self.JS_READ_METHODS:
                operation: FileIOOperationType = "read"
            elif method in self.JS_WRITE_METHODS:
                operation = "write"
            elif method in {"open", "close"}:
                operation = "unknown" if method == "open" else "close"
            else:
                continue

            path = self._first_string_argument(text)

            results.append(
                self._make_operation(
                    node,
                    operation,
                    method,
                    relative_path,
                    line_offset,
                    path=path,
                )
            )

        return results
