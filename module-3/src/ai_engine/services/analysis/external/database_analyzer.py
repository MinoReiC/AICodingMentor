
from __future__ import annotations

import re
from typing import Literal

from tree_sitter import Node
from tree_sitter_language_pack import Pack

from ai_engine.schemas.code_analysis import CodeLocation


DatabaseOperationType = Literal[
    "connect",
    "select",
    "insert",
    "update",
    "delete",
    "query",
    "commit",
    "rollback",
    "close",
    "unknown",
]


class DatabaseOperation:
    def __init__(
        self,
        operation: DatabaseOperationType,
        api: str,
        query: str | None,
        database: str | None,
        location: CodeLocation,
    ) -> None:
        self.operation = operation
        self.api = api
        self.query = query
        self.database = database
        self.location = location


class DatabaseAnalysisResult:
    def __init__(
        self,
        language: str,
        operations: list[DatabaseOperation],
    ) -> None:
        self.language = language
        self.operations = operations

    @property
    def has_database_operations(self) -> bool:
        return bool(self.operations)


class DatabaseAnalyzer:
    """Detect common database operations using Tree-sitter."""

    SUPPORTED_LANGUAGES = {
        "python",
        "java",
        "cpp",
        "javascript",
    }

    CONNECT_METHODS = {
        "connect",
        "getConnection",
        "createConnection",
        "createPool",
        "create_engine",
    }

    CLOSE_METHODS = {
        "close",
        "end",
        "dispose",
    }

    TRANSACTION_METHODS = {
        "commit",
        "rollback",
    }

    QUERY_METHODS = {
        "execute",
        "executemany",
        "executeQuery",
        "executeUpdate",
        "query",
        "raw",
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
    ) -> DatabaseAnalysisResult:
        parser = Pack.default().parser(self.language)
        tree = parser.parse(code.encode("utf-8"))

        operations: list[DatabaseOperation] = []
        known_handles: set[str] = set()

        nodes = list(self._walk(tree.root_node))

        # Identify variables assigned from known database constructors.
        for node in nodes:
            if node.type == "variable_declarator":
                value = node.child_by_field_name("value")
                name = node.child_by_field_name("name")

                if value is not None and name is not None:
                    if self._is_connection_expression(value):
                        known_handles.add(self._text(name))

            elif node.type == "assignment":
                left = node.child_by_field_name("left")
                right = node.child_by_field_name("right")

                if left is not None and right is not None:
                    if self._is_connection_expression(right):
                        known_handles.add(self._text(left))

        for node in nodes:
            if node.type not in {
                "call",
                "call_expression",
                "method_invocation",
            }:
                continue

            operation = self._analyze_call(
                node=node,
                known_handles=known_handles,
                relative_path=relative_path,
                line_offset=line_offset,
            )

            if operation is not None:
                operations.append(operation)

        return DatabaseAnalysisResult(
            language=self.language,
            operations=operations,
        )

    def _analyze_call(
        self,
        node: Node,
        known_handles: set[str],
        relative_path: str | None,
        line_offset: int,
    ) -> DatabaseOperation | None:
        function = self._function_node(node)

        if function is None:
            return None

        receiver = None

        if node.type == "method_invocation":
            receiver = node.child_by_field_name("object")
            method = self._text(function)

            if receiver is not None:
                api = f"{self._text(receiver)}.{method}"
            else:
                api = method
        else:
            api = self._text(function)
            method = api.split(".")[-1].split("->")[-1]

        arguments = self._arguments(node)
        first_argument = arguments[0] if arguments else None

        query = self._string_value(first_argument)
        database = None

        if method in self.CONNECT_METHODS:
            operation: DatabaseOperationType = "connect"

            if first_argument is not None:
                database = self._string_value(first_argument)

        elif method in self.CLOSE_METHODS:
            if not self._is_database_receiver(
                function, known_handles, receiver
            ):
                return None

            operation = "close"

        elif method in self.TRANSACTION_METHODS:
            if not self._is_database_receiver(
                function, known_handles, receiver
            ):
                return None

            operation = method  # type: ignore[assignment]

        elif method in self.QUERY_METHODS:
            if not self._is_database_receiver(
                function, known_handles, receiver
            ):
                return None

            operation = self._classify_query(query)

        else:
            return None

        location = CodeLocation(
            relative_path=relative_path,
            start_line=node.start_point.row + line_offset,
            start_column=node.start_point.column,
            end_line=node.end_point.row + line_offset,
            end_column=node.end_point.column,
        )

        return DatabaseOperation(
            operation=operation,
            api=api,
            query=query,
            database=database,
            location=location,
        )

    def _is_connection_expression(self, node: Node) -> bool:
        text = self._text(node)

        patterns = (
            r"\b(connect|getConnection|createConnection|createPool|create_engine)\s*\(",
            r"\b(createStatement|prepareStatement|prepareCall)\s*\(",
        )

        return any(
            re.search(pattern, text)
            for pattern in patterns
        )
    
    def _is_database_receiver(
        self,
        function: Node,
        known_handles: set[str],
        receiver: Node | None = None,
    ) -> bool:
        text = self._text(function)

        if self.language == "java":
            if receiver is None:
                return False

            receiver_name = self._text(receiver)

            return (
                receiver_name in known_handles
                or receiver_name.lower() in {
                    "conn",
                    "connection",
                    "stmt",
                    "statement",
                    "ps",
                    "preparedstatement",
                }
            )

        if self.language == "cpp":
            return bool(
                re.search(
                    r"\b(db|database|conn|connection|sqlite|mysql)\s*(?:\.|->)",
                    text,
                    re.IGNORECASE,
                )
            )

        if self.language == "python":
            if re.search(
                r"\b(sqlite3|psycopg2|pymysql|mysql|cursor|connection|conn|engine)\s*\.",
                text,
                re.IGNORECASE,
            ):
                return True

        if self.language == "javascript":
            if re.search(
                r"\b(connection|pool|client|db|knex)\s*\.",
                text,
                re.IGNORECASE,
            ):
                return True

        receiver_name = self._receiver_name(function)

        return (
            receiver_name in known_handles
            if receiver_name
            else False
        )

    def _receiver_name(self, function: Node) -> str | None:
        text = self._text(function)

        match = re.search(r"([\w$]+)\s*(?:\.|->)\s*[\w$]+$", text)

        return match.group(1) if match else None

    def _classify_query(
        self,
        query: str | None,
    ) -> DatabaseOperationType:
        if not query:
            return "query"

        normalized = query.strip()

        normalized = re.sub(
            r"^(?:--[^\n]*\n|/\*.*?\*/\s*)+",
            "",
            normalized,
            flags=re.DOTALL,
        )

        match = re.match(
            r"([a-zA-Z]+)",
            normalized,
        )

        if match is None:
            return "query"

        keyword = match.group(1).upper()

        mapping: dict[str, DatabaseOperationType] = {
            "SELECT": "select",
            "INSERT": "insert",
            "UPDATE": "update",
            "DELETE": "delete",
        }

        return mapping.get(keyword, "query")

    def _function_node(self, node: Node) -> Node | None:
        if node.type == "method_invocation":
            return node.child_by_field_name("name")

        if node.type == "call_expression":
            return node.child_by_field_name("function")

        if node.type == "call":
            return node.child_by_field_name("function")

        return None

    def _arguments(self, node: Node) -> list[Node]:
        arguments = node.child_by_field_name("arguments")

        if arguments is None:
            return []

        return [
            child
            for child in arguments.named_children
        ]

    def _string_value(self, node: Node | None) -> str | None:
        if node is None:
            return None

        if node.type in {
            "string",
            "string_literal",
            "interpreted_string_literal",
        }:
            text = self._text(node)

            if len(text) >= 2:
                quote = text[0]

                if quote in {"'", '"', "`"}:
                    return text[1:-1]

            return text

        return None

    def _text(self, node: Node) -> str:
        return node.text.decode("utf-8", errors="replace").strip()

    def _walk(self, node: Node):
        yield node

        for child in node.children:
            yield from self._walk(child)
