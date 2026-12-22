import logging
import posixpath
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Callable

from ai_engine.schemas.analysis_response import ErrorLocation, Finding
from ai_engine.schemas.code_analysis import CodeFileAnalysis
from ai_engine.schemas.analysis_request import ProjectFileContext

logger = logging.getLogger(__name__)

_LANGUAGE_BY_EXTENSION = {
    ".c": "cpp",
    ".cc": "cpp",
    ".cpp": "cpp",
    ".cxx": "cpp",
    ".h": "cpp",
    ".hh": "cpp",
    ".hpp": "cpp",
    ".hxx": "cpp",
    ".java": "java",
    ".cjs": "javascript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".py": "python",
    ".pyi": "python",
}
_UNSUPPORTED_CODE_EXTENSIONS = {".ts", ".tsx"}
_MAX_EVIDENCE_PER_FILE = 6


@dataclass
class ProjectAnalysisResult:
    analyses: list[CodeFileAnalysis] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)


def _normalized_path(path: str | None) -> str:
    return (path or "").replace("\\", "/").strip("/").casefold()


def _language_for(path: str) -> str | None:
    return _LANGUAGE_BY_EXTENSION.get(PurePosixPath(path).suffix.casefold())


def _matching_module_paths(
    source: CodeFileAnalysis,
    module: str,
    analyses_by_path: dict[str, CodeFileAnalysis],
) -> list[CodeFileAnalysis]:
    path = _normalized_path(source.relative_path)
    module = module.strip().strip("\"'")
    if not module or not path:
        return []

    source_directory = path.rsplit("/", 1)[0] if "/" in path else ""
    expected_stems: set[str] = set()
    if source.language == "python":
        leading_dots = len(module) - len(module.lstrip("."))
        module_name = module[leading_dots:].replace(".", "/")
        if leading_dots:
            parts = source_directory.split("/") if source_directory else []
            up_count = max(leading_dots - 1, 0)
            base = "/".join(parts[: max(0, len(parts) - up_count)])
            expected_stems.add("/".join(part for part in (base, module_name) if part))
        else:
            expected_stems.add(module_name)
    elif source.language in {"cpp", "javascript"} and module.startswith(
        (".", "/")
    ):
        resolved = posixpath.normpath(
            posixpath.join(source_directory, module)
        ).casefold()
        if resolved == ".." or resolved.startswith("../"):
            return []
        if source.language == "cpp" and PurePosixPath(resolved).suffix:
            resolved = str(PurePosixPath(resolved).with_suffix(""))
        if source.language == "javascript" and PurePosixPath(resolved).suffix in {
            ".cjs",
            ".js",
            ".jsx",
            ".mjs",
        }:
            resolved = str(PurePosixPath(resolved).with_suffix(""))
        expected_stems.add(resolved)
    else:
        module_path = module.replace("\\", "/")
        if source.language in {"python", "java"} and "/" not in module_path:
            module_path = module_path.replace(".", "/")
        if source.language == "cpp" and PurePosixPath(module_path).suffix:
            module_path = str(PurePosixPath(module_path).with_suffix(""))
        expected_stems.add(module_path.casefold().lstrip("/"))

    matches = []
    for candidate_path, candidate in analyses_by_path.items():
        candidate_stem = str(PurePosixPath(candidate_path).with_suffix(""))
        candidate_stem = candidate_stem.removesuffix("/__init__")
        for expected in expected_stems:
            if candidate_stem == expected or candidate_stem.endswith("/" + expected):
                matches.append(candidate)
                break

    return matches


def _is_top_level_symbol(analysis: CodeFileAnalysis, name: str) -> bool:
    return any(
        symbol.name == name and symbol.parent_symbol is None
        for symbol in analysis.symbols
    )


def _has_python_submodule(
    target: CodeFileAnalysis,
    name: str,
    analyses_by_path: dict[str, CodeFileAnalysis],
) -> bool:
    target_path = _normalized_path(target.relative_path)
    target_stem = str(PurePosixPath(target_path).with_suffix(""))
    if target_stem.endswith("/__init__"):
        package_stem = target_stem.removesuffix("/__init__")
    else:
        return False
    return any(
        candidate_path in {
            f"{package_stem}/{name}.py",
            f"{package_stem}/{name}/__init__.py",
        }
        for candidate_path in analyses_by_path
    )


def analyze_cross_file_imports(
    analyses: list[CodeFileAnalysis],
) -> tuple[list[str], list[Finding]]:
    analyses_by_path = {
        _normalized_path(analysis.relative_path): analysis
        for analysis in analyses
        if analysis.relative_path
    }
    dependencies: list[str] = []
    findings: list[Finding] = []

    for source in analyses:
        source_path = source.relative_path
        if not source_path:
            continue
        for reference in source.imports:
            targets = _matching_module_paths(
                source,
                reference.module,
                analyses_by_path,
            )
            targets = [
                target
                for target in targets
                if _normalized_path(target.relative_path)
                != _normalized_path(source_path)
            ]
            if len(targets) != 1:
                continue

            target = targets[0]
            target_path = target.relative_path or ""
            dependencies.append(
                f"Cross-file dependency: {source_path} imports "
                f"{reference.module} from {target_path}."
            )
            if source.language != "python":
                continue

            for imported_name in reference.imported_names:
                if imported_name == "*" or _is_top_level_symbol(target, imported_name):
                    continue
                if _has_python_submodule(target, imported_name, analyses_by_path):
                    continue

                line = reference.location.start_line
                message = (
                    f"{source_path} imports '{imported_name}' from "
                    f"{target_path}, but that top-level symbol was not found "
                    "in the analyzed file."
                )
                findings.append(
                    Finding(
                        category="NAME_RESOLUTION",
                        error_type="MissingImportedSymbol",
                        error_code="cross-file-missing-symbol",
                        error_location=ErrorLocation(
                            relative_path=source_path,
                            line=line,
                        ),
                        root_cause=f"Bằng chứng liên file: {message}",
                        finding_status="SUSPECTED",
                        confidence=0.76,
                        evidence=[message],
                        sources=["cross_file_import"],
                    )
                )

    return dependencies, findings


def analyze_related_files(
    project_files: list[ProjectFileContext],
    primary_path: str | None,
    analysis_runner: Callable[..., Any],
) -> ProjectAnalysisResult:
    result = ProjectAnalysisResult()
    seen_paths = {_normalized_path(primary_path)}

    for project_file in project_files:
        path = project_file.relative_path
        normalized_path = _normalized_path(path)
        if normalized_path in seen_paths:
            continue
        seen_paths.add(normalized_path)

        language = _language_for(path)
        if language is None:
            if PurePosixPath(path).suffix.casefold() in _UNSUPPORTED_CODE_EXTENSIONS:
                result.limitations.append(
                    f"{path}: TypeScript chưa có bộ phân tích tĩnh chuyên biệt."
                )
            continue

        try:
            analysis_result = analysis_runner(
                language,
                project_file.content,
                path,
                1,
                project_file.diagnostics,
            )
        except Exception as exc:
            logger.error(
                "Related-file analysis failed for %s (%s)",
                path,
                type(exc).__name__,
            )
            result.limitations.append(
                f"{path}: phân tích tĩnh thất bại ({type(exc).__name__})."
            )
            continue

        if analysis_result.code_analysis is None:
            result.limitations.extend(
                f"{path}: {item}" for item in analysis_result.limitations
            )
            continue

        result.analyses.append(analysis_result.code_analysis)
        result.evidence.extend(
            f"[{path}] {item}"
            for item in analysis_result.evidence[:_MAX_EVIDENCE_PER_FILE]
        )
        result.limitations.extend(
            f"{path}: {item}" for item in analysis_result.limitations
        )

    return result
