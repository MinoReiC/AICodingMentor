import ast
import html
import re
import textwrap
import unicodedata

from markdown_it import MarkdownIt

from .ollama_runtime import InvalidModelOutput

_MARKDOWN = MarkdownIt("commonmark", {"html": True})
_HTML_CODE = re.compile(r"<\s*/?\s*(?:code|pre|script|textarea)\b", re.IGNORECASE)
_INLINE_EXPRESSION = re.compile(r"\b\w+(?:\.\w+)*(?:\[[^\[\]\n]+\]|\([^()\n]*\))")
_INLINE_ASSIGNMENT = re.compile(r"\b[A-Za-z_]\w*\s*(?:[+\-:]?=(?!=))\s*(?:[\w'\"\[\{(]|-\d)")
_CODE_PREFIX = re.compile(r"\s*(?:def\s|class\s|(?:if|elif|else|for|while|try|except|with)\b.*:)")
_PYTHON_STATEMENT = (
    ast.Assign, ast.AnnAssign, ast.AugAssign, ast.Return, ast.Raise, ast.Import, ast.ImportFrom,
    ast.Delete, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Assert, ast.Yield,
    ast.If, ast.For, ast.While, ast.Try, ast.With,
)


def _normalize(value: str) -> str:
    # Normalize presentation tricks while keeping whitespace inside string literals intact.
    return "".join(character for character in unicodedata.normalize("NFKC", html.unescape(value))
                   if unicodedata.category(character) != "Cf")


def _lines(value: str) -> list[str]:
    return [line.rstrip() for line in textwrap.dedent(value).strip("\n").splitlines()]


def _is_plain_code(line: str) -> bool:
    line = line.strip()
    if _CODE_PREFIX.match(line) or _INLINE_EXPRESSION.search(line) or _INLINE_ASSIGNMENT.search(line):
        return True
    try:
        nodes = ast.parse(line).body
    except (SyntaxError, ValueError, RecursionError):
        return False
    return any(
        isinstance(node, _PYTHON_STATEMENT)
        or (isinstance(node, ast.Expr) and isinstance(node.value, (ast.NamedExpr, ast.Lambda, ast.Yield)))
        for node in nodes
    )


def enforce_pedagogy(level: str, original: str, suggested_code: str | None, texts: list[str]) -> None:
    if level == "Level 3":
        return
    if suggested_code is not None:
        raise InvalidModelOutput("Level 1–2 require suggested_code=null.")

    source = _normalize(original)
    inline_quotes = 0
    block_lines = 0
    for raw in texts:
        text = _normalize(raw)
        if _HTML_CODE.search(text):
            raise InvalidModelOutput("HTML code markup is not allowed in hints.")
        for token in _MARKDOWN.parse(text):
            if token.type in {"fence", "code_block"}:
                excerpt = _lines(token.content)
                block_lines += len(excerpt)
                original_lines = source.splitlines()
                if block_lines > 5 or (excerpt and not any(
                    _lines("\n".join(original_lines[index:index + len(excerpt)])) == excerpt
                    for index in range(len(original_lines) - len(excerpt) + 1)
                )):
                    raise InvalidModelOutput("Hint contains a new or oversized code block.")
            if token.type != "inline":
                continue
            plain = []
            for child in token.children or ():
                if child.type == "code_inline":
                    inline_quotes += 1
                    if (inline_quotes > 1 or not child.content.strip()
                            or not any(child.content.strip() == line.strip() for line in source.splitlines())):
                        raise InvalidModelOutput("Hint may quote at most one original code line inline.")
                elif child.type == "text":
                    plain.append(child.content)
                elif child.type in {"softbreak", "hardbreak"}:
                    plain.append("\n")
            if any(_is_plain_code(line) for line in "".join(plain).splitlines()):
                raise InvalidModelOutput("Hint contains unmarked code.")
