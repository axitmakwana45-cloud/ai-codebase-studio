from typing import Any
from app.schemas.rag import(
    ContextBuildResponse,
    ContextSource,
)

from app.services.rag.reranker import RerankedResult

class ContextBuilder:
    """
    Bulid llm context from reranked code chunk.

    the reranker provides:
        -chunk_id
        - score
        - content
        - original_result
    
        the original result provides code metadata.
    """

    def __init__(
            self,
            *,
            max_chunks : int = 8,
            max_context_chars : int = 30000,
    ):
        if (
            not isinstance(max_chunks,int) or isinstance(max_chunks,bool)
            or max_chunks < 1
        ): 
            raise ValueError("max_chunk must be a positive integer")

        if (
            not isinstance(max_context_chars, int)
            or isinstance(max_context_chars, bool)
            or max_context_chars < 1
        ):
            raise ValueError(
                "max_context_chars must be a positive integer"
            )

        self.max_chunks = max_chunks
        self.max_context_chars = max_context_chars

    @staticmethod
    def _get_value(
        obj : Any,
        field : str,
        deafult : Any = None,
    )-> Any:
        """
        Read metadata from either a dictionary or object.
        """      

        if isinstance(obj,dict):
            return obj.get(field,deafult)

        return getattr(obj,field,deafult)

    @classmethod
    def _get_metadata(
        cls,
        result : RerankedResult,
    )-> dict[str,Any]:
        """
        Extract source metadata from the original
        hybrid-search result.
        """

        original = result.original_result

        return {
            "file_path" : cls._get_value(
                original,
                "file_path"
            ),
            "language": cls._get_value(
                original,
                "language",
            ),
            "symbol_name": cls._get_value(
                original,
                "symbol_name",
            ),
            "qualified_name": cls._get_value(
                original,
                "qualified_name",
            ),
            "start_line": cls._get_value(
                original,
                "start_line",
            ),
            "end_line": cls._get_value(
                original,
                "end_line",
            ),
            "commit_sha": cls._get_value(
                original,
                "commit_sha",
            ),
        }

    @staticmethod
    def _format_chunk(
        *,
        source_id: str,
        file_path: str,
        start_line: int,
        end_line: int,
        content: str,
    ) -> str:
        """
        Format a code chunk for the LLM.
        """

        return (
            f"[Source: {source_id}]\n"
            f"File: {file_path}\n"
            f"Lines: {start_line}-{end_line}\n\n"
            f"{content.strip()}"
        )   

    def build(
        self,
        results: list[RerankedResult],
    ) -> ContextBuildResponse:
        """
        Assemble reranked code chunks into LLM context.

        Results are expected in reranked order.
        """

        if not isinstance(results, list):
            raise ValueError(
                "results must be a list"
            )

        context_parts: list[str] = []
        sources: list[ContextSource] = []

        seen_chunk_ids = set()
        current_context_chars = 0
        context_truncated = False

        for result in results:
            if len(sources) >= self.max_chunks:
                context_truncated = True
                break

            if not isinstance(result, RerankedResult):
                continue

            chunk_id = result.chunk_id

            if chunk_id is None:
                continue

            if chunk_id in seen_chunk_ids:
                continue

            content = result.content

            if (
                not isinstance(content, str)
                or not content.strip()
            ):
                continue

            metadata = self._get_metadata(result)

            file_path = metadata["file_path"]
            start_line = metadata["start_line"]
            end_line = metadata["end_line"]

            if (
                not isinstance(file_path, str)
                or not file_path.strip()
            ):
                continue

            if (
                not isinstance(start_line, int)
                or isinstance(start_line, bool)
                or start_line < 1
            ):
                continue

            if (
                not isinstance(end_line, int)
                or isinstance(end_line, bool)
                or end_line < start_line
            ):
                continue

            source_id = f"source_{len(sources) + 1}"

            formatted_chunk = self._format_chunk(
                source_id=source_id,
                file_path=file_path,
                start_line=start_line,
                end_line=end_line,
                content=content,
            )

            separator = "\n\n"

            required_chars = (
                len(formatted_chunk)
                + (
                    len(separator)
                    if context_parts
                    else 0
                )
            )

            remaining_chars = (
                self.max_context_chars
                - current_context_chars
            )

            if required_chars > remaining_chars:
                context_truncated = True

                if remaining_chars <= 0:
                    break

                # Do not include partial code chunks.
                break

            context_parts.append(formatted_chunk)

            current_context_chars += required_chars

            seen_chunk_ids.add(chunk_id)

            sources.append(
                ContextSource(
                    source_id=source_id,
                    chunk_id=chunk_id,
                    file_path=file_path,
                    language=metadata["language"],
                    symbol_name=metadata["symbol_name"],
                    qualified_name=metadata["qualified_name"],
                    start_line=start_line,
                    end_line=end_line,
                    score=float(result.score),
                    commit_sha=metadata["commit_sha"],
                )
            )

        context = "\n\n".join(context_parts)

        return ContextBuildResponse(
            context=context,
            sources=sources,
            chunks_included=len(sources),
            context_truncated=context_truncated,
        )
