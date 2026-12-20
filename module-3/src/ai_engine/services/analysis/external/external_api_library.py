
from __future__ import annotations

import re
import sys
from typing import Literal

from pydantic import BaseModel, Field
from tree_sitter import Node
from tree_sitter_language_pack import Pack

from ai_engine.schemas.code_analysis import CodeLocation, ImportReference


ExternalDependencyKind = Literal[
    "standard_library",
    "third_party",
    "local",
    "system_header",
    "unknown",
]


class ExternalDependency(BaseModel):
    """A dependency detected from source-code imports."""

    name: str
    kind: ExternalDependencyKind
    location: CodeLocation
    import_reference: ImportReference


class ExternalAnalysisResult(BaseModel):
    """External dependency analysis result for one source file."""

    language: str
    imports: list[ImportReference] = Field(default_factory=list)
    dependencies: list[ExternalDependency] = Field(default_factory=list)


class ExternalApiLibraryAnalyzer:
    """Detect imported libraries and external dependencies with Tree-sitter."""

    SUPPORTED_LANGUAGES = {"python", "java", "cpp", "javascript"}

    JAVA_STANDARD_PREFIXES = (
        "java.",
        "javax.",
        "jdk.",
        "sun.",
    )

    CPP_STANDARD_HEADERS = {
        "algorithm",
        "array",
        "atomic",
        "bitset",
        "cassert",
        "cctype",
        "cerrno",
        "cfloat",
        "climits",
        "cmath",
        "complex",
        "condition_variable",
        "cstddef",
        "cstdint",
        "cstdio",
        "cstdlib",
        "cstring",
        "ctime",
        "deque",
        "exception",
        "filesystem",
        "fstream",
        "functional",
        "future",
        "iomanip",
        "ios",
        "iostream",
        "istream",
        "iterator",
        "limits",
        "list",
        "map",
        "memory",
        "mutex",
        "new",
        "numeric",
        "optional",
        "queue",
        "random",
        "set",
        "sstream",
        "stack",
        "stdexcept",
        "string",
        "string_view",
        "thread",
        "tuple",
        "type_traits",
        "typeinfo",
        "unordered_map",
        "unordered_set",
        "utility",
        "variant",
        "vector",
    }

    NODE_BUILTINS = {
        "assert",
        "buffer",
        "child_process",
        "cluster",
        "console",
        "crypto",
        "dgram",
        "diagnostics_channel",
        "dns",
        "domain",
        "events",
        "fs",
        "http",
        "http2",
        "https",
        "module",
        "net",
        "os",
        "path",
        "perf_hooks",
        "process",
        "querystring",
        "readline",
        "stream",
        "string_decoder",
        "timers",
        "tls",
        "tty",
        "url",
        "util",
        "v8",
        "vm",
        "wasi",
        "worker_threads",
        "zlib",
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
    ) -> ExternalAnalysisResult:
        """Analyze imports and classify detected dependencies."""

        if line_offset < 1:
            raise ValueError("line_offset must be >= 1")

        if not code.strip():
            return ExternalAnalysisResult(language=self.language)

        # Keep parser creation local to this call to avoid retaining
        # native Tree-sitter objects across threads.
        parser = Pack.default().parser(self.language)
        tree = parser.parse(code.encode("utf-8"))

        imports: list[ImportReference] = []

        if self.language == "python":
            imports = self._extract_python_imports(
                tree.root_node, relative_path, line_offset
            )
        elif self.language == "java":
            imports = self._extract_java_imports(
                tree.root_node, relative_path, line_offset
            )
        elif self.language == "cpp":
            imports = self._extract_cpp_imports(
                tree.root_node, relative_path, line_offset
            )
        elif self.language == "javascript":
            imports = self._extract_javascript_imports(
                tree.root_node, relative_path, line_offset
            )

        dependencies = [
            ExternalDependency(
                name=reference.module,
                kind=self._classify(reference),
                location=reference.location,
                import_reference=reference,
            )
            for reference in imports
        ]

        return ExternalAnalysisResult(
            language=self.language,
            imports=imports,
            dependencies=dependencies,
        )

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

    @staticmethod
    def _node_text(node: Node) -> str:
        return node.text.decode("utf-8", errors="replace")

    def _walk(self, node: Node):
        yield node
        for child in node.children:
            yield from self._walk(child)

    def _extract_python_imports(
        self,
        root: Node,
        relative_path: str | None,
        line_offset: int,
    ) -> list[ImportReference]:
        results: list[ImportReference] = []

        for node in self._walk(root):
            text = self._node_text(node).strip()

            if node.type == "import_statement":
                match = re.match(r"^import\s+(.+)$", text, re.DOTALL)
                if not match:
                    continue

                for item in match.group(1).split(","):
                    item = item.strip()
                    alias_match = re.match(
                        r"^([\w.]+)(?:\s+as\s+(\w+))?$", item
                    )
                    if not alias_match:
                        continue

                    results.append(
                        ImportReference(
                            module=alias_match.group(1),
                            alias=alias_match.group(2),
                            location=self._location(
                                node, relative_path, line_offset
                            ),
                        )
                    )

            elif node.type == "import_from_statement":
                match = re.match(
                    r"^from\s+([.\w]*)\s+import\s+(.+)$",
                    text,
                    re.DOTALL,
                )
                if not match:
                    continue

                module = match.group(1)
                imported_text = match.group(2).strip()
                imported_text = imported_text.strip("()").replace("\\\n", " ")

                imported_names = []
                for item in imported_text.split(","):
                    item = item.strip()
                    if not item or item == "*":
                        if item == "*":
                            imported_names.append("*")
                        continue

                    name_match = re.match(
                        r"^(\w+)(?:\s+as\s+\w+)?$", item
                    )
                    if name_match:
                        imported_names.append(name_match.group(1))

                results.append(
                    ImportReference(
                        module=module or ".",
                        imported_names=imported_names,
                        is_relative=module.startswith("."),
                        location=self._location(
                            node, relative_path, line_offset
                        ),
                    )
                )

        return results

    def _extract_java_imports(
        self,
        root: Node,
        relative_path: str | None,
        line_offset: int,
    ) -> list[ImportReference]:
        results: list[ImportReference] = []

        for node in self._walk(root):
            if node.type != "import_declaration":
                continue

            text = self._node_text(node).strip()
            match = re.match(
                r"^import\s+(?:static\s+)?([\w.*]+)\s*;$",
                text,
            )
            if not match:
                continue

            imported_name = match.group(1)

            results.append(
                ImportReference(
                    module=imported_name,
                    imported_names=[],
                    location=self._location(
                        node, relative_path, line_offset
                    ),
                )
            )

        return results

    def _extract_cpp_imports(
        self,
        root: Node,
        relative_path: str | None,
        line_offset: int,
    ) -> list[ImportReference]:
        results: list[ImportReference] = []

        for node in self._walk(root):
            if node.type != "preproc_include":
                continue

            text = self._node_text(node).strip()
            match = re.match(
                r'^#\s*include\s*([<"])([^>"]+)[>"]',
                text,
            )
            if not match:
                continue

            delimiter = match.group(1)
            header = match.group(2)

            results.append(
                ImportReference(
                    module=header,
                    location=self._location(
                        node, relative_path, line_offset
                    ),
                )
            )

        return results

    def _extract_javascript_imports(
        self,
        root: Node,
        relative_path: str | None,
        line_offset: int,
    ) -> list[ImportReference]:
        results: list[ImportReference] = []
        seen: set[tuple[str, int]] = set()

        for node in self._walk(root):
            text = self._node_text(node).strip()

            if node.type == "import_statement":
                # Supports:
                # import x from "package";
                # import { x } from "package";
                # import "package";
                match = re.search(
                    r"""(?:\bfrom\s*)?(['"])([^'"]+)\1""",
                    text,
                )
                if not match:
                    continue

                module = match.group(2)
                imported_names: list[str] = []

                clause_match = re.match(
                    r"^import\s+(.+?)\s+from\s+['\"]",
                    text,
                    re.DOTALL,
                )
                if clause_match:
                    clause = clause_match.group(1).strip()
                    if clause and not clause.startswith("type "):
                        imported_names.append(clause)

                key = (module, node.start_point.row)
                if key not in seen:
                    seen.add(key)
                    results.append(
                        ImportReference(
                            module=module,
                            imported_names=imported_names,
                            is_relative=module.startswith((".", "/")),
                            location=self._location(
                                node, relative_path, line_offset
                            ),
                        )
                    )

            elif node.type == "call_expression":
                # Only literal require("package") calls are statically
                # resolvable. Dynamic require expressions are ignored.
                match = re.search(
                    r"""^require\s*\(\s*(['"])([^'"]+)\1\s*\)$""",
                    text,
                )
                if not match:
                    continue

                module = match.group(2)
                key = (module, node.start_point.row)

                if key not in seen:
                    seen.add(key)
                    results.append(
                        ImportReference(
                            module=module,
                            is_relative=module.startswith((".", "/")),
                            location=self._location(
                                node, relative_path, line_offset
                            ),
                        )
                    )

        return results

    def _classify(
        self,
        reference: ImportReference,
    ) -> ExternalDependencyKind:
        module = reference.module

        if self.language == "python":
            if reference.is_relative:
                return "local"

            top_level = module.split(".", 1)[0]
            if top_level in sys.stdlib_module_names:
                return "standard_library"

            # A bare Python module can be either a project module
            # or an installed third-party package.
            return "unknown"

        if self.language == "java":
            if module.startswith(self.JAVA_STANDARD_PREFIXES):
                return "standard_library"
            return "unknown"

        if self.language == "cpp":
            if module in self.CPP_STANDARD_HEADERS:
                return "standard_library"

            # Quoted includes conventionally refer to project files.
            # The delimiter is not retained in ImportReference, so
            # unresolved headers remain unknown here.
            return "unknown"

        if self.language == "javascript":
            if module.startswith((".", "/")):
                return "local"

            normalized = module.removeprefix("node:")
            if normalized in self.NODE_BUILTINS:
                return "standard_library"

            return "third_party"

        return "unknown"
