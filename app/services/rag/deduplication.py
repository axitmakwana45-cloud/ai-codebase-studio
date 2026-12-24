
import ast
import hashlib
import re
import textwrap

from dataclasses import dataclass
from typing import Callable, TypeVar


T = TypeVar("T")


@dataclass(frozen=True)
class DeduplicationResult:
    results: list
    duplicates_removed: int


def content_fingerprint(content: str) -> str:
    """
    Create a fingerprint for Python function body.

    Function signature, comments and formatting are ignored.
    Function body structure and identifiers are preserved.
    """

    try:
        tree = ast.parse(textwrap.dedent(content))

        function_node = next(
            (
                node
                for node in tree.body
                if isinstance(
                    node,
                    (ast.FunctionDef, ast.AsyncFunctionDef),
                )
            ),
            None,
        )

        if function_node is not None:
            body = ast.Module(
                body=function_node.body,
                type_ignores=[],
            )

            normalized = ast.dump(
                body,
                annotate_fields=True,
                include_attributes=False,
            )

        else:
            normalized = re.sub(
                r"\s+",
                " ",
                content,
            ).strip()

    except SyntaxError:
        normalized = re.sub(
            r"\s+",
            " ",
            content,
        ).strip()

    return hashlib.sha256(
        normalized.encode("utf-8")
    ).hexdigest()


def deduplicate_by_content(
    results: list[T],
    *,
    get_content: Callable[[T], str],
) -> DeduplicationResult:

    unique_results = []
    seen_fingerprints = set()

    duplicates_removed = 0

    for result in results:

        content = get_content(result)

        if not isinstance(content, str):
            raise TypeError(
                "Chunk content must be a string"
            )

        if not content.strip():
            continue

        fingerprint = content_fingerprint(content)

        if fingerprint in seen_fingerprints:
            duplicates_removed += 1
            continue

        seen_fingerprints.add(fingerprint)
        unique_results.append(result)

    return DeduplicationResult(
        results=unique_results,
        duplicates_removed=duplicates_removed,
    )
