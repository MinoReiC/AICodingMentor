
from collections import defaultdict
from typing import Iterable

from ai_engine.schemas.code_analysis import CodeSymbol


_SCOPE_KINDS = {"class", "function", "method"}


class SymbolTable:
    """
    Stores code symbols and resolves names using lexical scopes.

    Scope information is derived from:
    - CodeSymbol.parent_symbol, when available.
    - CodeSymbol.qualified_name, as a fallback.

    Duplicate declarations are preserved so that later semantic
    analysis can report them instead of silently overwriting symbols.
    """

    def __init__(self) -> None:
        self._symbols: list[CodeSymbol] = []
        self._by_name: dict[str, list[CodeSymbol]] = defaultdict(list)
        self._by_qualified_name: dict[str, list[CodeSymbol]] = defaultdict(list)
        self._scope_parents: dict[str, str | None] = {}

    @property
    def symbols(self) -> tuple[CodeSymbol, ...]:
        """Return all registered symbols in insertion order."""
        return tuple(self._symbols)

    def add(self, symbol: CodeSymbol) -> None:
        """Register one symbol without discarding duplicate declarations."""
        self._symbols.append(symbol)
        self._by_name[symbol.name].append(symbol)

        if symbol.qualified_name:
            self._by_qualified_name[symbol.qualified_name].append(symbol)

        if self._is_scope_symbol(symbol):
            scope_name = self._symbol_scope_name(symbol)
            if scope_name:
                self._scope_parents[scope_name] = self._parent_scope(symbol)

    def extend(self, symbols: Iterable[CodeSymbol]) -> None:
        """Register multiple symbols."""
        for symbol in symbols:
            self.add(symbol)

    def find_all(self, name: str) -> tuple[CodeSymbol, ...]:
        """Return every symbol with the given simple name."""
        return tuple(self._by_name.get(name, ()))

    def find_by_qualified_name(
        self,
        qualified_name: str,
    ) -> tuple[CodeSymbol, ...]:
        """Return every symbol with the given qualified name."""
        return tuple(self._by_qualified_name.get(qualified_name, ()))

    def lookup(
        self,
        name: str,
        scope: str | None = None,
    ) -> CodeSymbol | None:
        """
        Resolve a symbol from the given lexical scope.

        Lookup order:
        1. Exact qualified name, if name is qualified.
        2. Current scope.
        3. Parent scopes.
        4. Global scope.

        When scope is None, only global symbols are considered.
        If multiple declarations exist in the same scope, the first
        registered declaration is returned. Duplicates remain available
        through find_all() and symbols_in_scope().
        """
        if not name:
            return None

        if "." in name:
            matches = self._by_qualified_name.get(name, ())
            return matches[0] if matches else None

        for current_scope in self._scope_chain(scope):
            for symbol in self._by_name.get(name, ()):
                if self._effective_scope(symbol) == current_scope:
                    return symbol

        # Global scope
        for symbol in self._by_name.get(name, ()):
            if self._effective_scope(symbol) is None:
                return symbol

        return None

    def symbols_in_scope(
        self,
        scope: str | None,
    ) -> tuple[CodeSymbol, ...]:
        """Return symbols declared directly inside a scope."""
        return tuple(
            symbol
            for symbol in self._symbols
            if self._effective_scope(symbol) == scope
        )

    def _scope_chain(self, scope: str | None) -> tuple[str, ...]:
        """Build the current-to-parent lexical scope chain."""
        if scope is None:
            return ()

        result: list[str] = []
        visited: set[str] = set()
        current: str | None = scope

        while current and current not in visited:
            visited.add(current)
            result.append(current)

            parent = self._scope_parents.get(current)

            if parent is None:
                # Fallback for qualified scopes not registered as symbols.
                if "." in current:
                    parent = current.rsplit(".", 1)[0]
                else:
                    break

            current = parent

        return tuple(result)

    def _effective_scope(self, symbol: CodeSymbol) -> str | None:
        """Determine the scope in which a symbol is declared."""
        if symbol.parent_symbol:
            return self._resolve_scope_reference(symbol.parent_symbol)

        if symbol.qualified_name and "." in symbol.qualified_name:
            return symbol.qualified_name.rsplit(".", 1)[0]

        return None

    def _parent_scope(self, symbol: CodeSymbol) -> str | None:
        """Determine the parent scope of a class/function/method."""
        if symbol.parent_symbol:
            return self._resolve_scope_reference(symbol.parent_symbol)

        if symbol.qualified_name and "." in symbol.qualified_name:
            return symbol.qualified_name.rsplit(".", 1)[0]

        return None

    def _symbol_scope_name(self, symbol: CodeSymbol) -> str | None:
        """Get the canonical name used to identify a scope."""
        return symbol.qualified_name or symbol.name

    def _resolve_scope_reference(self, reference: str) -> str:
        """
        Resolve parent_symbol to a canonical scope name.

        Prefer an exact qualified name. A simple name is accepted only
        when it identifies exactly one scope symbol.
        """
        exact = self._by_qualified_name.get(reference, ())
        if exact:
            return self._symbol_scope_name(exact[0]) or reference

        candidates = [
            symbol
            for symbol in self._by_name.get(reference, ())
            if self._is_scope_symbol(symbol)
        ]

        if len(candidates) == 1:
            return self._symbol_scope_name(candidates[0]) or reference

        return reference

    @staticmethod
    def _is_scope_symbol(symbol: CodeSymbol) -> bool:
        return symbol.kind in _SCOPE_KINDS
