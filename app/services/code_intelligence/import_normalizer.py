
import ast
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class NormalizedImport:
    source_path: str
    language: str
    module: str
    imported_names: tuple[str, ...] = ()
    line_number: int | None = None


def normalize_import(
    source_path: str,
    language: str,
    statement: str,
    line_number: int | None = None,
) -> list[NormalizedImport]:
    language = language.lower()
    statement = statement.strip()

    if language in {"python", "py"}:
        return _normalize_python(
            source_path, statement, line_number
        )

    if language in {"javascript", "js", "typescript", "ts", "tsx"}:
        return _normalize_javascript(
            source_path, language, statement, line_number
        )

    return []


def _normalize_python(
    source_path: str,
    statement: str,
    line_number: int | None,
) -> list[NormalizedImport]:
    try:
        node = ast.parse(statement).body
    except SyntaxError:
        return []

    results = []

    for item in node:
        if isinstance(item, ast.Import):
            for alias in item.names:
                results.append(
                    NormalizedImport(
                        source_path=source_path,
                        language="python",
                        module=alias.name,
                        imported_names=(alias.asname or alias.name.split(".")[0],),
                        line_number=line_number,
                    )
                )

        elif isinstance(item, ast.ImportFrom):
            prefix = "." * item.level
            module = prefix + (item.module or "")
            names = tuple(
                alias.asname or alias.name
                for alias in item.names
            )

            results.append(
                NormalizedImport(
                    source_path=source_path,
                    language="python",
                    module=module,
                    imported_names=names,
                    line_number=line_number,
                )
            )

    return results


def _normalize_javascript(
    source_path: str,
    language: str,
    statement: str,
    line_number: int | None,
) -> list[NormalizedImport]:
    # Static ES module imports:
    # import x from "./x.js"
    # import { x } from "./x.js"
    # import "./setup.js"
    # export { x } from "./x.js"
    match = re.search(
        r"""(?:\bimport\s+(?:[^'"]*?\s+from\s+)?|\bexport\s+[^'"]*?\s+from\s+)['"]([^'"]+)['"]""",
        statement,
    )

    if match:
        module = match.group(1)
        names = _extract_js_import_names(statement)

        return [
            NormalizedImport(
                source_path=source_path,
                language=language,
                module=module,
                imported_names=tuple(names),
                line_number=line_number,
            )
        ]

    # Dynamic import("./module.js")
    match = re.search(r"""\bimport\s*\(\s*['"]([^'"]+)['"]\s*\)""", statement)

    if match:
        return [
            NormalizedImport(
                source_path=source_path,
                language=language,
                module=match.group(1),
                line_number=line_number,
            )
        ]

    # CommonJS: require("./module.js")
    match = re.search(r"""\brequire\s*\(\s*['"]([^'"]+)['"]\s*\)""", statement)

    if match:
        return [
            NormalizedImport(
                source_path=source_path,
                language=language,
                module=match.group(1),
                line_number=line_number,
            )
        ]

    return []


def _extract_js_import_names(statement: str) -> list[str]:
    # Extract named imports from: import { a, b as c } from "./x.js"
    match = re.search(r"\{([^{}]+)\}", statement)

    if match:
        names = []

        for part in match.group(1).split(","):
            name = part.strip()

            if not name:
                continue

            # Keep the imported/original name rather than its local alias.
            name = re.split(r"\s+as\s+", name)[0].strip()

            if name:
                names.append(name)

        return names

    # Namespace/default imports are intentionally represented conservatively.
    match = re.search(
        r"\bimport\s+([A-Za-z_$][\w$]*)\s+from\b",
        statement,
    )

    return [match.group(1)] if match else []
