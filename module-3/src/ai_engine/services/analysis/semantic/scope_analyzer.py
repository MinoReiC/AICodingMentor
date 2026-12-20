
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from ai_engine.schemas.code_analysis import CodeLocation, CodeSymbol


@dataclass
class Scope:
    """Represents a lexical scope in source code."""

    scope_id: str
    name: str
    scope_type: str
    parent: Scope | None = None
    location: CodeLocation | None = None

    symbols: dict[str, list[CodeSymbol]] = field(default_factory=dict)
    children: list[Scope] = field(default_factory=list)

    def add_symbol(self, symbol: CodeSymbol) -> None:
        self.symbols.setdefault(symbol.name, []).append(symbol)

    def find_local(self, name: str) -> list[CodeSymbol]:
        return list(self.symbols.get(name, []))


@dataclass(frozen=True)
class ScopeResolution:
    name: str
    symbol: CodeSymbol | None
    resolved_scope: Scope | None
    is_local: bool
    shadowed_scopes: tuple[str, ...]

    @property
    def found(self) -> bool:
        return self.symbol is not None


class ScopeAnalyzer:
    SCOPE_KINDS = {"class", "function", "method"}

    def __init__(self) -> None:
        self.global_scope = Scope(
            scope_id="global",
            name="<global>",
            scope_type="global",
        )
        self._scopes: dict[str, Scope] = {
            "global": self.global_scope
        }

    @property
    def scopes(self) -> dict[str, Scope]:
        return dict(self._scopes)

    def build(self, symbols: Iterable[CodeSymbol]) -> Scope:
        self.global_scope = Scope(
            scope_id="global",
            name="<global>",
            scope_type="global",
        )
        self._scopes = {"global": self.global_scope}

        items = list(symbols)

        scope_symbols = [
            symbol for symbol in items
            if symbol.kind in self.SCOPE_KINDS
        ]

        scope_symbols.sort(
            key=lambda symbol: (
                len(self._qualified_parts(symbol)),
                symbol.location.start_line,
            )
        )

        for symbol in scope_symbols:
            self._create_scope(symbol)

        for symbol in items:
            if symbol.kind in self.SCOPE_KINDS:
                scope_id = ".".join(self._qualified_parts(symbol))
                scope = self._scopes.get(scope_id)

                if scope is not None and scope.parent is not None:
                    scope.parent.add_symbol(symbol)

                continue

            self._find_declaration_scope(symbol).add_symbol(symbol)

        return self.global_scope

    @staticmethod
    def _qualified_parts(symbol: CodeSymbol) -> list[str]:
        if symbol.qualified_name:
            return [
                part for part in symbol.qualified_name.split(".")
                if part
            ]

        if symbol.parent_symbol:
            return [
                part for part in symbol.parent_symbol.split(".")
                if part
            ] + [symbol.name]

        return [symbol.name]

    @staticmethod
    def _scope_type(symbol: CodeSymbol) -> str:
        if symbol.kind == "class":
            return "class"
        if symbol.kind == "method":
            return "method"
        return "function"

    def _create_scope(self, symbol: CodeSymbol) -> Scope:
        parts = self._qualified_parts(symbol)
        scope_id = ".".join(parts)

        existing = self._scopes.get(scope_id)
        if existing is not None:
            if existing.location is None:
                existing.location = symbol.location
            return existing

        parent = self._find_parent_scope(parts[:-1])

        scope = Scope(
            scope_id=scope_id,
            name=symbol.name,
            scope_type=self._scope_type(symbol),
            parent=parent,
            location=symbol.location,
        )

        parent.children.append(scope)
        self._scopes[scope_id] = scope
        return scope

    def _find_parent_scope(self, parts: list[str]) -> Scope:
        if not parts:
            return self.global_scope

        return self._scopes.get(
            ".".join(parts),
            self.global_scope,
        )

    def _find_declaration_scope(self, symbol: CodeSymbol) -> Scope:
        if symbol.parent_symbol:
            parent_scope = self._scopes.get(symbol.parent_symbol)
            if parent_scope is not None:
                return parent_scope

        if symbol.qualified_name and "." in symbol.qualified_name:
            parent_id = symbol.qualified_name.rsplit(".", 1)[0]
            parent_scope = self._scopes.get(parent_id)

            if parent_scope is not None:
                return parent_scope

        return self.global_scope

    def get_scope(self, scope_id: str) -> Scope | None:
        return self._scopes.get(scope_id)

    def resolve_scope_at(
        self,
        location: CodeLocation,
    ) -> Scope:
        """
        Return the deepest known scope containing a source location.
        Falls back to global when no scope range contains the location.
        """
        candidates = [
            scope
            for scope in self._scopes.values()
            if scope.scope_type != "global"
            and scope.location is not None
            and self._contains_location(scope.location, location)
        ]

        if not candidates:
            return self.global_scope

        return max(
            candidates,
            key=self._scope_depth,
        )

    @staticmethod
    def _contains_location(
        scope_location: CodeLocation,
        target: CodeLocation,
    ) -> bool:
        if (
            scope_location.relative_path
            and target.relative_path
            and scope_location.relative_path != target.relative_path
        ):
            return False

        if target.start_line < scope_location.start_line:
            return False

        if target.start_line > scope_location.end_line:
            return False

        if (
            target.start_line == scope_location.start_line
            and target.start_column < scope_location.start_column
        ):
            return False

        if (
            target.end_line == scope_location.end_line
            and target.end_column > scope_location.end_column
        ):
            return False

        return True

    @staticmethod
    def _scope_depth(scope: Scope) -> int:
        depth = 0
        current = scope.parent

        while current is not None:
            depth += 1
            current = current.parent

        return depth

    def resolve(
        self,
        name: str,
        scope_id: str = "global",
    ) -> ScopeResolution:
        current = self._scopes.get(scope_id)

        if current is None:
            raise KeyError(f"Unknown scope: {scope_id}")

        nearest_symbol = None
        nearest_scope = None
        shadowed: list[str] = []

        while current is not None:
            candidates = current.find_local(name)

            if candidates:
                if nearest_symbol is None:
                    nearest_symbol = candidates[-1]
                    nearest_scope = current
                else:
                    shadowed.append(current.scope_id)

            current = current.parent

        return ScopeResolution(
            name=name,
            symbol=nearest_symbol,
            resolved_scope=nearest_scope,
            is_local=(
                nearest_scope is not None
                and nearest_scope.scope_id == scope_id
            ),
            shadowed_scopes=tuple(shadowed),
        )

    def get_visible_symbols(
        self,
        scope_id: str,
    ) -> dict[str, CodeSymbol]:
        scope = self._scopes.get(scope_id)

        if scope is None:
            raise KeyError(f"Unknown scope: {scope_id}")

        visible: dict[str, CodeSymbol] = {}
        current: Scope | None = scope

        while current is not None:
            for name, candidates in current.symbols.items():
                if name not in visible and candidates:
                    visible[name] = candidates[-1]

            current = current.parent

        return visible
