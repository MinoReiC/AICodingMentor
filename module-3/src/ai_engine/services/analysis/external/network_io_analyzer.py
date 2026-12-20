
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field
from tree_sitter import Node
from tree_sitter_language_pack import Pack

from ai_engine.schemas.code_analysis import CodeLocation


NetworkOperationType = Literal[
    "http_request",
    "connect",
    "send",
    "receive",
    "listen",
    "accept",
    "bind",
    "close",
    "unknown",
]


class NetworkOperation(BaseModel):
    """A network operation detected in source code."""

    operation: NetworkOperationType
    api: str
    target: str | None = None
    protocol: str | None = None
    location: CodeLocation


class NetworkIOAnalysisResult(BaseModel):
    """Network I/O analysis result for one source file."""

    language: str
    operations: list[NetworkOperation] = Field(default_factory=list)

    @property
    def has_network_io(self) -> bool:
        return bool(self.operations)


class NetworkIOAnalyzer:
    """Detect common network operations using Tree-sitter."""

    SUPPORTED_LANGUAGES = {"python", "java", "cpp", "javascript"}

    HTTP_METHODS = {
        "get", "post", "put", "patch", "delete",
        "head", "options", "request",
    }

    SOCKET_METHODS = {
        "connect": "connect",
        "send": "send",
        "sendall": "send",
        "write": "send",
        "recv": "receive",
        "recvfrom": "receive",
        "receive": "receive",
        "read": "receive",
        "listen": "listen",
        "accept": "accept",
        "bind": "bind",
        "close": "close",
    }

    PYTHON_HTTP_MODULES = {
        "requests",
        "httpx",
        "urllib",
        "aiohttp",
    }

    JAVA_SOCKET_TYPES = {
        "Socket",
        "ServerSocket",
        "DatagramSocket",
        "MulticastSocket",
    }

    JS_HTTP_APIS = {
        "fetch",
        "request",
    }

    JS_SOCKET_APIS = {
        "connect",
        "write",
        "send",
        "end",
        "listen",
        "accept",
        "bind",
        "close",
        "on",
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
    ) -> NetworkIOAnalysisResult:
        if line_offset < 1:
            raise ValueError("line_offset must be >= 1")

        if not code.strip():
            return NetworkIOAnalysisResult(language=self.language)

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

        return NetworkIOAnalysisResult(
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
        operation: NetworkOperationType,
        api: str,
        relative_path: str | None,
        line_offset: int,
        target: str | None = None,
        protocol: str | None = None,
    ) -> NetworkOperation:
        return NetworkOperation(
            operation=operation,
            api=api,
            target=target,
            protocol=protocol,
            location=self._location(
                node, relative_path, line_offset
            ),
        )

    @staticmethod
    def _strings(text: str) -> list[str]:
        return [
            match.group(2)
            for match in re.finditer(
                r"""(['"])(.*?)\1""", text, re.DOTALL
            )
        ]

    @staticmethod
    def _first_string(text: str) -> str | None:
        strings = NetworkIOAnalyzer._strings(text)
        return strings[0] if strings else None

    @staticmethod
    def _method_from_call(text: str) -> tuple[str, str | None] | None:
        match = re.match(
            r"(?:(.*?)\s*\.\s*)?([A-Za-z_$]\w*)\s*\(",
            text,
            re.DOTALL,
        )
        if not match:
            return None

        return match.group(2), match.group(1)

    @staticmethod
    def _http_protocol(target: str | None) -> str | None:
        if not target:
            return None

        if target.startswith("https://"):
            return "https"
        if target.startswith("http://"):
            return "http"

        return None

    def _analyze_python(
        self,
        root: Node,
        relative_path: str | None,
        line_offset: int,
    ) -> list[NetworkOperation]:
        results: list[NetworkOperation] = []

        for node in self._walk(root):
            if node.type != "call":
                continue

            text = self._text(node)
            parsed = self._method_from_call(text)
            if not parsed:
                continue

            method, receiver = parsed
            strings = self._strings(text)
            target = strings[0] if strings else None

            # HTTP client calls: requests.get(), httpx.post(), etc.
            if receiver:
                module = receiver.split(".", 1)[0]

                if (
                    module in self.PYTHON_HTTP_MODULES
                    and method in self.HTTP_METHODS
                ):
                    results.append(
                        self._make_operation(
                            node,
                            "http_request",
                            f"{receiver}.{method}",
                            relative_path,
                            line_offset,
                            target=target,
                            protocol=self._http_protocol(target),
                        )
                    )
                    continue

            # Socket operations: sock.connect(), sock.recv(), etc.
            if receiver and method in self.SOCKET_METHODS:
                results.append(
                    self._make_operation(
                        node,
                        self.SOCKET_METHODS[method],
                        method,
                        relative_path,
                        line_offset,
                        target=target,
                    )
                )
                continue

            # Standard-library urllib/http client calls.
            if receiver and (
                receiver.startswith("urllib.")
                or receiver.startswith("http.client.")
            ):
                if method in {"urlopen", "request", "open"}:
                    results.append(
                        self._make_operation(
                            node,
                            "http_request",
                            f"{receiver}.{method}",
                            relative_path,
                            line_offset,
                            target=target,
                        )
                    )

        return results

    def _analyze_java(
        self,
        root: Node,
        relative_path: str | None,
        line_offset: int,
    ) -> list[NetworkOperation]:
        results: list[NetworkOperation] = []
        socket_handles: set[str] = set()
        server_handles: set[str] = set()

        for node in self._walk(root):
            if node.type == "variable_declarator":
                text = self._text(node)
                match = re.match(
                    r"([A-Za-z_]\w*)\s*=\s*new\s+"
                    r"(Socket|ServerSocket|DatagramSocket|MulticastSocket)"
                    r"\s*\(",
                    text,
                )

                if match:
                    variable, class_name = match.groups()

                    if class_name == "ServerSocket":
                        server_handles.add(variable)
                    else:
                        socket_handles.add(variable)

            if node.type == "object_creation_expression":
                text = self._text(node)
                match = re.match(
                    r"new\s+(Socket|ServerSocket|DatagramSocket|MulticastSocket)"
                    r"\s*\(",
                    text,
                )

                if not match:
                    continue

                class_name = match.group(1)
                strings = self._strings(text)
                target = strings[0] if strings else None

                if class_name == "ServerSocket":
                    operation = "listen"
                else:
                    operation = "connect"

                results.append(
                    self._make_operation(
                        node,
                        operation,
                        class_name,
                        relative_path,
                        line_offset,
                        target=target,
                        protocol="tcp" if class_name in {
                            "Socket", "ServerSocket"
                        } else "udp",
                    )
                )

            if node.type != "method_invocation":
                continue

            text = self._text(node)

            # Nested stream operations:
            # socket.getInputStream().read()
            # socket.getOutputStream().write(...)
            if "getInputStream()" in text and re.search(
                r"\.read\s*\(", text
            ):
                results.append(
                    self._make_operation(
                        node, "receive", "getInputStream().read",
                        relative_path, line_offset,
                    )
                )
                continue

            if "getOutputStream()" in text and re.search(
                r"\.write\s*\(", text
            ):
                results.append(
                    self._make_operation(
                        node, "send", "getOutputStream().write",
                        relative_path, line_offset,
                    )
                )
                continue

            match = re.match(
                r"([A-Za-z_]\w*)\s*\.\s*([A-Za-z_]\w*)\s*\(",
                text,
            )
            if not match:
                continue

            receiver, method = match.groups()

            if method == "accept" and receiver in server_handles:
                operation = "accept"
            elif method == "connect" and receiver in socket_handles:
                operation = "connect"
            elif method == "close" and (
                receiver in socket_handles or receiver in server_handles
            ):
                operation = "close"
            else:
                continue

            strings = self._strings(text)

            results.append(
                self._make_operation(
                    node,
                    operation,
                    method,
                    relative_path,
                    line_offset,
                    target=strings[0] if strings else None,
                )
            )

        return results

    def _analyze_cpp(
        self,
        root: Node,
        relative_path: str | None,
        line_offset: int,
    ) -> list[NetworkOperation]:
        results: list[NetworkOperation] = []

        api_map: dict[str, NetworkOperationType] = {
            "socket": "unknown",
            "connect": "connect",
            "send": "send",
            "sendto": "send",
            "write": "send",
            "recv": "receive",
            "recvfrom": "receive",
            "read": "receive",
            "listen": "listen",
            "accept": "accept",
            "bind": "bind",
            "close": "close",
            "closesocket": "close",
        }

        for node in self._walk(root):
            if node.type != "call_expression":
                continue

            text = self._text(node)
            parsed = self._method_from_call(text)

            if not parsed:
                continue

            method, _receiver = parsed
            operation = api_map.get(method)

            if operation is None:
                continue

            strings = self._strings(text)

            results.append(
                self._make_operation(
                    node,
                    operation,
                    method,
                    relative_path,
                    line_offset,
                    target=strings[0] if strings else None,
                    protocol="socket" if method == "socket" else None,
                )
            )

        return results

    def _analyze_javascript(
        self,
        root: Node,
        relative_path: str | None,
        line_offset: int,
    ) -> list[NetworkOperation]:
        results: list[NetworkOperation] = []

        for node in self._walk(root):
            if node.type != "call_expression":
                continue

            text = self._text(node)
            parsed = self._method_from_call(text)

            if not parsed:
                continue

            method, receiver = parsed
            strings = self._strings(text)
            target = strings[0] if strings else None

            if method in self.JS_HTTP_APIS:
                results.append(
                    self._make_operation(
                        node,
                        "http_request",
                        method,
                        relative_path,
                        line_offset,
                        target=target,
                        protocol=self._http_protocol(target),
                    )
                )
                continue

            if method in {"get", "post", "put", "patch", "delete"}:
                if receiver and receiver.split(".", 1)[0] in {
                    "axios", "got", "superagent",
                }:
                    results.append(
                        self._make_operation(
                            node,
                            "http_request",
                            f"{receiver}.{method}",
                            relative_path,
                            line_offset,
                            target=target,
                            protocol=self._http_protocol(target),
                        )
                    )
                    continue

            if method == "on":
                # Socket data events are treated as receive operations.
                if target in {"data", "message"}:
                    operation = "receive"
                else:
                    continue
            elif method in self.SOCKET_METHODS:
                operation = self.SOCKET_METHODS[method]
            else:
                continue

            results.append(
                self._make_operation(
                    node,
                    operation,
                    method,
                    relative_path,
                    line_offset,
                    target=target,
                )
            )

        return results
