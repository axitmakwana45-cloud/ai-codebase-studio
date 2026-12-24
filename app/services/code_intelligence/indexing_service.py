
from datetime import datetime, timezone
import hashlib
import logging

from sqlalchemy.orm import Session

from app.models.code_dependency import CodeDependency
from app.models.code_chunk import CodeChunk
from app.models.code_file import CodeFile
from app.models.code_index_state import CodeIndexState
from app.models.code_symbol import CodeSymbol
from app.models.repository import Repository
from app.models.repository_analysis import RepositoryAnalysis

from app.services.github.client import GitHubClient
from app.services.code_intelligence.source_service import (
    retrieve_repository_sources,
)
from app.services.code_intelligence.parser_registry import parse_file
from app.services.code_intelligence.symbol_extractor import extract_symbols
from app.services.code_intelligence.metrics import calculate_file_metrics
from app.services.code_intelligence.dependency_graph import (
    build_dependency_graph,
)
from app.services.rag.chunk_persistence import persist_code_chunks

logger = logging.getLogger(__name__)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


async def index_repository(
    db: Session,
    repository: Repository,
    access_token: str,
    ref: str | None = None,
    analysis_id: int | None = None,
) -> dict:
    """
    Fully index a repository and persist its files, symbols, metrics,
    dependencies, index state, and optional analysis-job result.

    This implementation replaces the previous index. Incremental
    indexing will be implemented separately.
    """
    selected_ref = ref or repository.default_branch

    if not selected_ref:
        raise ValueError("Repository has no default branch; provide ref.")

    # Validate the optional analysis job before starting work.
    analysis_job = None

    if analysis_id is not None:
        analysis_job = (
            db.query(RepositoryAnalysis)
            .filter(
                RepositoryAnalysis.id == analysis_id,
                RepositoryAnalysis.repository_id == repository.id,
            )
            .first()
        )

        if analysis_job is None:
            raise ValueError(
                "Analysis job not found for this repository."
            )

        analysis_job.status = "running"
        analysis_job.requested_ref = selected_ref
        analysis_job.started_at = utc_now()
        analysis_job.completed_at = None
        analysis_job.error_message = None
        analysis_job.result_summary = None
        db.commit()

    # Persist the index's running state before performing external work.
    state = (
        db.query(CodeIndexState)
        .filter(CodeIndexState.repository_id == repository.id)
        .first()
    )

    if state is None:
        state = CodeIndexState(repository_id=repository.id)
        db.add(state)

    state.status = "running"
    state.error_message = None
    state.started_at = utc_now()
    state.completed_at = None
    db.commit()

    try:
        # Retrieve source files from GitHub.
        async with GitHubClient(access_token) as client:
            retrieval = await retrieve_repository_sources(
                client=client,
                owner=repository.owner,
                repo=repository.name,
                ref=selected_ref,
            )

        # Parse supported files and calculate code intelligence data.
        analyses: dict[str, dict] = {}
        imports_by_file: dict[str, list] = {}
        language_by_file: dict[str, str] = {}

        for source_file in retrieval.files:
            parsed_file = parse_file(
                source_file.content,
                source_file.path,
            )

            if not parsed_file.supported or parsed_file.result is None:
                continue

            parsed = parsed_file.result

            extraction = extract_symbols(
                parsed,
                source_path=source_file.path,
            )

            metrics = calculate_file_metrics(
                parsed=parsed,
                extraction=extraction,
                source_path=source_file.path,
            )

            analyses[source_file.path] = {
                "source": source_file,
                "parsed": parsed,
                "extraction": extraction,
                "metrics": metrics,
            }

            imports_by_file[source_file.path] = extraction.imports
            language_by_file[source_file.path] = parsed.language

        graph = build_dependency_graph(
            repository_files=[
                item.path for item in retrieval.files
            ],
            imports_by_file=imports_by_file,
            language_by_file=language_by_file,
        )

        # All index replacement operations below belong to one transaction.
        old_files = (
            db.query(CodeFile)
            .filter(CodeFile.repository_id == repository.id)
            .all()
        )

        old_file_ids = [item.id for item in old_files]
        chunks_deleted = 0

        if old_file_ids:
            chunks_deleted = (
                db.query(CodeChunk)
                .filter(CodeChunk.code_file_id.in_(old_file_ids))
                .count()
            )

            db.query(CodeDependency).filter(
                (
                    CodeDependency.source_file_id.in_(old_file_ids)
                )
                | (
                    CodeDependency.target_file_id.in_(old_file_ids)
                )
            ).delete(synchronize_session=False)

            db.query(CodeSymbol).filter(
                CodeSymbol.code_file_id.in_(old_file_ids)
            ).delete(synchronize_session=False)

            db.query(CodeFile).filter(
                CodeFile.id.in_(old_file_ids)
            ).delete(synchronize_session=False)

        file_rows: dict[str, CodeFile] = {}

        for source_file in retrieval.files:
            analysis = analyses.get(source_file.path)

            content_hash = hashlib.sha256(
                source_file.content.encode("utf-8")
            ).hexdigest()

            if analysis:
                metrics = analysis["metrics"]
                language = analysis["parsed"].language
                has_syntax_errors = metrics.has_syntax_errors
            else:
                metrics = None
                language = source_file.language_hint
                has_syntax_errors = False

            row = CodeFile(
                repository_id=repository.id,
                path=source_file.path,
                language=language,
                content_hash=content_hash,
                blob_sha=source_file.blob_sha,
                total_lines=metrics.total_lines if metrics else 0,
                blank_lines=metrics.blank_lines if metrics else 0,
                comment_lines=metrics.comment_lines if metrics else 0,
                code_lines=metrics.code_lines if metrics else 0,
                function_count=metrics.function_count if metrics else 0,
                class_count=metrics.class_count if metrics else 0,
                average_cyclomatic_complexity=(
                    metrics.average_cyclomatic_complexity
                    if metrics
                    else 0.0
                ),
                max_cyclomatic_complexity=(
                    metrics.max_cyclomatic_complexity
                    if metrics
                    else 0
                ),
                has_syntax_errors=has_syntax_errors,
            )

            db.add(row)
            file_rows[source_file.path] = row

        # Obtain IDs for the newly inserted files.
        db.flush()

        symbol_count = 0
        chunks_created = 0

        for path, analysis in analyses.items():
            file_row = file_rows[path]
            extraction = analysis["extraction"]

            for symbol in extraction.symbols:
                db.add(
                    CodeSymbol(
                        code_file_id=file_row.id,
                        symbol_id=symbol.symbol_id,
                        kind=symbol.kind,
                        name=symbol.name,
                        qualified_name=symbol.qualified_name,
                        signature=symbol.signature,
                        start_line=symbol.start_line,
                        end_line=symbol.end_line,
                        decorators=list(symbol.decorators),
                        parameters=list(symbol.parameters),
                        return_annotation=symbol.return_annotation,
                        parent_name=symbol.parent_name,
                        is_async=symbol.is_async,
                    )
                )
                symbol_count += 1

            chunks_created += persist_code_chunks(
                db=db,
                file_row=file_row,
                analysis=analysis,
                commit_sha=retrieval.commit_sha,
            )

        dependency_count = 0

        for edge in graph.edges:
            source_row = file_rows.get(edge.source_path)
            target_row = file_rows.get(edge.target_path)

            if source_row is None or target_row is None:
                continue

            db.add(
                CodeDependency(
                    source_file_id=source_row.id,
                    target_file_id=target_row.id,
                    import_statement=edge.import_statement,
                    line_number=edge.line_number,
                )
            )
            dependency_count += 1

        # Update the repository's index state.
        state = (
            db.query(CodeIndexState)
            .filter(CodeIndexState.repository_id == repository.id)
            .first()
        )

        if state is None:
            state = CodeIndexState(repository_id=repository.id)
            db.add(state)

        state.indexed_commit_sha = retrieval.commit_sha
        state.status = "completed"
        state.error_message = None
        state.completed_at = utc_now()

        # Build a stable result summary for the analysis job and API.
        summary = {
            "repository_id": repository.id,
            "repository": retrieval.repository,
            "requested_ref": retrieval.requested_ref,
            "commit_sha": retrieval.commit_sha,
            "retrieved_file_count": len(retrieval.files),
            "parsed_file_count": len(analyses),
            "unsupported_or_unparsed_file_count": (
                len(retrieval.files) - len(analyses)
            ),
            "symbol_count": symbol_count,
            "chunks_created": chunks_created,
            "chunks_deleted": chunks_deleted,
            "dependency_count": dependency_count,
            "unresolved_import_count": sum(
                len(items)
                for items in graph.unresolved_imports.values()
            ),
            "skipped": retrieval.skipped,
            "status": "completed",
        }

        if analysis_id is not None:
            analysis_job = (
                db.query(RepositoryAnalysis)
                .filter(
                    RepositoryAnalysis.id == analysis_id,
                    RepositoryAnalysis.repository_id == repository.id,
                )
                .first()
            )

            if analysis_job is None:
                raise ValueError("Analysis job no longer exists.")

            analysis_job.status = "completed"
            analysis_job.indexed_commit_sha = retrieval.commit_sha
            analysis_job.result_summary = summary
            analysis_job.error_message = None
            analysis_job.completed_at = utc_now()

        # Save all new index rows and the successful job result together.
        db.commit()

        return summary

    except Exception as exc:
        # Roll back index changes before recording the failure separately.
        db.rollback()

        logger.exception(
            "Repository indexing failed for repository_id=%s, analysis_id=%s",
            repository.id,
            analysis_id,
        )

        failure_time = utc_now()

        try:
            state = (
                db.query(CodeIndexState)
                .filter(
                    CodeIndexState.repository_id == repository.id
                )
                .first()
            )

            if state is None:
                state = CodeIndexState(repository_id=repository.id)
                db.add(state)

            state.status = "failed"
            state.error_message = str(exc)[:4000]
            state.completed_at = failure_time

            if analysis_id is not None:
                analysis_job = (
                    db.query(RepositoryAnalysis)
                    .filter(
                        RepositoryAnalysis.id == analysis_id,
                        RepositoryAnalysis.repository_id == repository.id,
                    )
                    .first()
                )

                if analysis_job is not None:
                    analysis_job.status = "failed"
                    analysis_job.error_message = str(exc)[:4000]
                    analysis_job.completed_at = failure_time

            db.commit()

        except Exception:
            db.rollback()
            logger.exception(
                "Could not persist indexing failure for repository_id=%s",
                repository.id,
            )

        raise
