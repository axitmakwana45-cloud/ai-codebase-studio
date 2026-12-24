import re

from dataclasses import dataclass
from typing import Literal

from app.schemas.rag import ContextSource


CitationValidationStatus = Literal[
    "valid",
    "uncited",
    "no_context",
]


# ==========================================
# Exceptions
# ==========================================

class SourceReferenceValidationError(ValueError):
    """Base source reference validation error."""


class InvalidSourceManifestError(
    SourceReferenceValidationError
):
    """Invalid or inconsistent source manifest."""


class InvalidSourceCitationError(
    SourceReferenceValidationError
):
    """Malformed or unknown source citation."""


# ==========================================
# Validation result
# ==========================================

@dataclass(frozen=True, slots=True)
class SourceReferenceValidationResult:

    status: CitationValidationStatus

    cited_sources: tuple[ContextSource, ...]

    available_source_count: int

    @property
    def cited_source_ids(self) -> tuple[str, ...]:

        return tuple(
            source.source_id
            for source in self.cited_sources
        )

    @property
    def cited_source_count(self) -> int:

        return len(self.cited_sources)


# ==========================================
# Source reference validator
# ==========================================

class SourceReferenceValidator:
    """
    Validate LLM citations against the source manifest
    supplied in the current repository context.

    This service does not access the database,
    execute tools or call an LLM.
    """

    SOURCE_ID_PATTERN = re.compile(
        r"source_[1-9][0-9]*"
    )

    CITATION_START_PATTERN = re.compile(
        r"\[\s*source_",
        re.IGNORECASE,
    )

    CITATION_PATTERN = re.compile(
        r"\[(source_[1-9][0-9]*)\]"
    )

    # ==========================================
    # Source manifest validation
    # ==========================================

    @classmethod
    def _build_source_map(
        cls,
        sources: tuple[ContextSource, ...],
    ) -> dict[str, ContextSource]:

        source_map: dict[str, ContextSource] = {}

        chunk_ids = set()

        for source in sources:

            if not isinstance(source, ContextSource):

                raise InvalidSourceManifestError(
                    "Invalid context source."
                )

            if not cls.SOURCE_ID_PATTERN.fullmatch(
                source.source_id
            ):

                raise InvalidSourceManifestError(
                    "Invalid source identifier."
                )

            if source.source_id in source_map:

                raise InvalidSourceManifestError(
                    "Duplicate source identifier."
                )

            if source.chunk_id in chunk_ids:

                raise InvalidSourceManifestError(
                    "Duplicate source chunk."
                )

            if (
                source.start_line < 1
                or source.end_line < source.start_line
            ):

                raise InvalidSourceManifestError(
                    "Invalid source line range."
                )

            source_map[source.source_id] = source

            chunk_ids.add(source.chunk_id)

        return source_map

    # ==========================================
    # Citation extraction
    # ==========================================

    @classmethod
    def extract_source_ids(
        cls,
        answer: str,
    ) -> tuple[str, ...]:

        if (
            not isinstance(answer, str)
            or not answer.strip()
            or "\x00" in answer
        ):

            raise InvalidSourceCitationError(
                "Invalid answer content."
            )

        source_ids: list[str] = []

        seen = set()

        for candidate in (
            cls.CITATION_START_PATTERN.finditer(answer)
        ):

            match = cls.CITATION_PATTERN.match(
                answer,
                candidate.start(),
            )

            if match is None:

                raise InvalidSourceCitationError(
                    "Malformed source citation."
                )

            source_id = match.group(1)

            if source_id in seen:

                continue

            seen.add(source_id)

            source_ids.append(source_id)

        return tuple(source_ids)

    # ==========================================
    # Validate answer citations
    # ==========================================

    @classmethod
    def validate(
        cls,
        *,
        answer: str,
        available_sources: tuple[ContextSource, ...],
    ) -> SourceReferenceValidationResult:

        source_map = cls._build_source_map(
            available_sources
        )

        cited_source_ids = cls.extract_source_ids(
            answer
        )

        cited_sources: list[ContextSource] = []

        for source_id in cited_source_ids:

            source = source_map.get(source_id)

            if source is None:

                raise InvalidSourceCitationError(
                    "Answer contains an unknown "
                    "source citation."
                )

            cited_sources.append(
                source.model_copy(deep=True)
            )

        if cited_sources:

            status = "valid"

        elif source_map:

            status = "uncited"

        else:

            status = "no_context"

        return SourceReferenceValidationResult(
            status=status,
            cited_sources=tuple(cited_sources),
            available_source_count=len(source_map),
        )


# ==========================================
# Service factory
# ==========================================

def get_source_reference_validator(
) -> SourceReferenceValidator:

    return SourceReferenceValidator()