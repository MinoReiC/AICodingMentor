
from __future__ import annotations

import re
from typing import Literal

from tree_sitter import Node
from tree_sitter_language_pack import Pack

from ai_engine.schemas.code_analysis import CodeLocation


EnvironmentConfigKind = Literal[
    "environment_variable",
    "system_property",
    "configuration",
]


class EnvironmentConfigReference:
    def __init__(
        self,
        kind: EnvironmentConfigKind,
        name: str,
        api: str,
        location: CodeLocation,
    ) -> None:
        self.kind = kind
        self.name = name
        self.api = api
        self.location = location


class EnvironmentConfigAnalysisResult:
    def __init__(
        self,
        language: str,
        references: list[EnvironmentConfigReference],
    ) -> None:
        self.language = language
        self.references = references

    @property
    def has_environment_config(self) -> bool:
        return bool(self.references)


class EnvironmentConfigAnalyzer:
    """Detect environment variables and configuration access."""

    SUPPORTED_LANGUAGES = {
        "python",
        "java",
        "cpp",
        "javascript",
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
    ) -> EnvironmentConfigAnalysisResult:
        parser = Pack.default().parser(self.language)
        tree = parser.parse(code.encode("utf-8"))

        references: list[EnvironmentConfigReference] = []
        seen: set[tuple[int, int, str, str]] = set()

        for node in self._walk(tree.root_node):
            reference = self._analyze_node(
                node=node,
                relative_path=relative_path,
                line_offset=line_offset,
            )

            if reference is None:
                continue

            key = (
                node.start_byte,
                node.end_byte,
                reference.kind,
                reference.name,
            )

            if key in seen:
                continue

            seen.add(key)
            references.append(reference)

        references.sort(
            key=lambda item: (
                item.location.start_line,
                item.location.start_column,
            )
        )

        return EnvironmentConfigAnalysisResult(
            language=self.language,
            references=references,
        )

    def _analyze_node(
        self,
        node: Node,
        relative_path: str | None,
        line_offset: int,
    ) -> EnvironmentConfigReference | None:
        text = self._text(node)

        if not self._is_candidate_node(node):
            return None

        kind: EnvironmentConfigKind | None = None
        name: str | None = None
        api: str | None = None

        if self.language == "python":
            match = re.search(
                r"\bos\.getenv\s*\(\s*(['\"])(.*?)\1",
                text,
            )

            if match:
                kind = "environment_variable"
                name = match.group(2)
                api = "os.getenv"

            if kind is None:
                match = re.search(
                    r"\bos\.environ(?:\.get)?\s*"
                    r"(?:\[\s*(['\"])(.*?)\1\s*\]"
                    r"|\(\s*(['\"])(.*?)\3)",
                    text,
                )

                if match:
                    kind = "environment_variable"
                    name = match.group(2) or match.group(4)
                    api = "os.environ"

            if kind is None:
                match = re.search(
                    r"""(?:require\s*\(\s*(['"])dotenv\1\s*\)\s*\.config\s*\(|dotenv\s*\.\s*config\s*\(|loadEnv\s*\(|loadConfig\s*\()""",
                    text,
                )

                if match:
                    kind = "configuration"
                    name = ".env"
                    api = match.group(1)

            if kind is None:
                match = re.search(
                    r"\b(?:load_dotenv|dotenv_values)\s*\(",
                    text,
                )

                if match:
                    kind = "configuration"
                    name = ".env"
                    api = match.group(0).split("(")[0].strip()

        elif self.language == "java":
            match = re.search(
                r"\bSystem\s*\.\s*getenv\s*\(\s*"
                r"(['\"])(.*?)\1",
                text,
            )

            if match:
                kind = "environment_variable"
                name = match.group(2)
                api = "System.getenv"

            if kind is None:
                match = re.search(
                    r"\bSystem\s*\.\s*getProperty\s*\(\s*"
                    r"(['\"])(.*?)\1",
                    text,
                )

                if match:
                    kind = "system_property"
                    name = match.group(2)
                    api = "System.getProperty"

            if kind is None:
                match = re.search(
                    r"\bResourceBundle\s*\.\s*getBundle\s*\(\s*"
                    r"(['\"])(.*?)\1",
                    text,
                )

                if match:
                    kind = "configuration"
                    name = match.group(2)
                    api = "ResourceBundle.getBundle"

        elif self.language == "cpp":
            match = re.search(
                r"\b(?:std\s*::\s*)?getenv\s*\(\s*"
                r"(['\"])(.*?)\1",
                text,
            )

            if match:
                kind = "environment_variable"
                name = match.group(2)
                api = "getenv"

        elif self.language == "javascript":
            match = re.search(
                r"\bprocess\s*\.\s*env\s*\.\s*([A-Za-z_$][\w$]*)",
                text,
            )

            if match:
                kind = "environment_variable"
                name = match.group(1)
                api = "process.env"

            if kind is None:
                match = re.search(
                    r"\bprocess\s*\.\s*env\s*"
                    r"\[\s*(['\"])(.*?)\1\s*\]",
                    text,
                )

                if match:
                    kind = "environment_variable"
                    name = match.group(2)
                    api = "process.env"

            if kind is None:
                match = re.search(
                    r"(?:\brequire\s*\(\s*(['\"])dotenv\1\s*\)"
                    r"\s*\.\s*config\s*\(|"
                    r"\bdotenv\s*\.\s*config\s*\(|"
                    r"\bloadEnv\s*\(|"
                    r"\bloadConfig\s*\()",
                    text,
                )

                if match:
                    kind = "configuration"
                    name = ".env"
                    api = match.group(0).split("(")[0].strip()

        if kind is None or name is None or api is None:
            return None

        location = CodeLocation(
            relative_path=relative_path,
            start_line=node.start_point.row + line_offset,
            start_column=node.start_point.column,
            end_line=node.end_point.row + line_offset,
            end_column=node.end_point.column,
        )

        return EnvironmentConfigReference(
            kind=kind,
            name=name,
            api=api,
            location=location,
        )

    def _is_candidate_node(self, node: Node) -> bool:
        candidate_types = {
            "python": {"call", "subscript"},
            "java": {"method_invocation"},
            "cpp": {"call_expression"},
            "javascript": {
                "member_expression",
                "subscript_expression",
                "subscript",
                "call_expression",
            },
        }

        return node.type in candidate_types[self.language]

    def _text(self, node: Node) -> str:
        return node.text.decode(
            "utf-8",
            errors="replace",
        ).strip()

    def _walk(self, node: Node):
        yield node

        for child in node.children:
            yield from self._walk(child)
