from datetime import datetime,timezone
from uuid import UUID
import hashlib
import logging

from sqlalchemy.orm import Session

from app.models.code_chunk import CodeChunk
from app.models.code_dependency import CodeDependency
from app.models.code_file import CodeFile
from app.models.code_index_state import CodeIndexState
from app.models.code_symbol import CodeSymbol
from app.models.repository import Repository
from app.models.repository_index_job import RepositoryIndexJob

from app.services.github.client import GitHubClient
from app.services.code_intelligence.source_service import (
    retrieve_repository_sources,
)
from app.services.rag.chunk_persistence import persist_code_chunks
from app.services.code_intelligence.parser_registry import parse_file
from app.services.code_intelligence.symbol_extractor import extract_symbols
from app.services.code_intelligence.metrics import calculate_file_metrics
from app.services.code_intelligence.dependency_graph import (
    build_dependency_graph,
)

logger = logging.getLogger(__name__)

def utc_now() -> datetime:
    return datetime.now(timezone.utc)

def _content_hash(content : str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()

def _update_file_metrics(
        file_row : CodeFile,
        source_file,
        analysis : dict | None,
) -> None:
    """Update source metadata and Phase 4 metrics on an existing file row."""

    file_row.content_hash = _content_hash(source_file.content)
    file_row.blob_sha = source_file.blob_sha

    if analysis is None:
        file_row.language = source_file.language_hint
        file_row.total_lines = 0
        file_row.blank_lines = 0
        file_row.comment_lines = 0
        file_row.code_lines = 0
        file_row.function_count = 0
        file_row.class_count = 0
        file_row.average_cyclomatic_complexity = 0.0
        file_row.max_cyclomatic_complexity = 0
        file_row.has_syntax_errors = False
        return

    metrics = analysis["metrics"]

    file_row.language = analysis["parsed"].language
    file_row.total_lines = metrics.total_lines
    file_row.blank_lines = metrics.blank_lines
    file_row.comment_lines = metrics.comment_lines
    file_row.code_lines = metrics.code_lines
    file_row.function_count = metrics.function_count
    file_row.class_count = metrics.class_count
    file_row.average_cyclomatic_complexity = (
        metrics.average_cyclomatic_complexity
    )
    file_row.max_cyclomatic_complexity = (
        metrics.max_cyclomatic_complexity
    )
    file_row.has_syntax_errors = metrics.has_syntax_errors


def _insert_symbols(
        db:Session,
        file_row:CodeFile,
        analysis : dict | None,
)-> int:
    """intser extracted symbols for a new or modified file. """

    if analysis is None:
        return 0

    count = 0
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
        count += 1

    return count
async def ingest_repository(
    db: Session,
    job_id: UUID,
    access_token: str,
) -> dict:
    """
    Incrementally ingest a repository for the RAG pipeline.

    Unchanged files retain their CodeFile IDs and CodeChunk rows.
    Modified files retain their CodeFile IDs but have stale symbols
    and chunks replaced.
    Deleted files are removed, including their dependent chunks.
    """

    job = (
        db.query(RepositoryIndexJob)
        .filter(RepositoryIndexJob.id == job_id)
        .first()
    )

    if job is None:
        raise ValueError("Repository indexing job not found.")

    repository = (
        db.query(Repository)
        .filter(Repository.id == job.repository_id)
        .first()
    )

    if repository is None:
        raise ValueError("Repository for indexing job was not found.")

    selected_ref = job.requested_ref or repository.default_branch

    if not selected_ref:
        raise ValueError(
            "Repository has no default branch; provide a ref."
        )

    now = utc_now()

    job.status = "running"
    job.started_at = now
    job.completed_at = None
    job.error_message = None
    db.commit()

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
    state.started_at = now
    state.completed_at = None
    db.commit()

    try:
        # 1. Retrieve the selected GitHub ref.
        async with GitHubClient(access_token) as client:
            retrieval = await retrieve_repository_sources(
                client=client,
                owner=repository.owner,
                repo=repository.name,
                ref=selected_ref,
            )

        job.target_commit_sha = retrieval.commit_sha
        db.commit()

        # 2. Parse supported files.
        #
        # We parse all supported files to rebuild the dependency graph,
        # but only persist symbol changes for new/modified files.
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

        # 3. Load existing file records.
        old_files = (
            db.query(CodeFile)
            .filter(CodeFile.repository_id == repository.id)
            .all()
        )

        old_files_by_path = {
            file_row.path: file_row
            for file_row in old_files
        }

        source_files_by_path = {
            source_file.path: source_file
            for source_file in retrieval.files
        }

        incoming_paths = set(source_files_by_path)
        existing_paths = set(old_files_by_path)

        added_paths = incoming_paths - existing_paths
        deleted_paths = existing_paths - incoming_paths

        modified_paths = set()
        unchanged_paths = set()

        force_reindex = job.force_reindex

        for path in incoming_paths & existing_paths:
            source_file = source_files_by_path[path]
            existing_file = old_files_by_path[path]

            new_hash = _content_hash(source_file.content)

            if force_reindex or existing_file.content_hash != new_hash:
                modified_paths.add(path)
            else:
                unchanged_paths.add(path)

        # 4. Refresh dependency edges.
        #
        # Dependency edges are rebuilt because imports in one file can
        # change the relationships of other files.
        old_file_ids = [
            file_row.id
            for file_row in old_files
        ]

        if old_file_ids:
            db.query(CodeDependency).filter(
                (
                    CodeDependency.source_file_id.in_(old_file_ids)
                )
                |
                (
                    CodeDependency.target_file_id.in_(old_file_ids)
                )
            ).delete(synchronize_session=False)

        # 5. Remove deleted files.
        chunks_deleted = 0

        for path in deleted_paths:
            file_row = old_files_by_path[path]

            chunks_deleted += (
                db.query(CodeChunk)
                .filter(CodeChunk.code_file_id == file_row.id)
                .count()
            )

            db.delete(file_row)

        # 6. Create new files and update modified files.
        file_rows: dict[str, CodeFile] = {}
        chunks_deleted_for_modified_files = 0

        for path, source_file in source_files_by_path.items():
            analysis = analyses.get(path)

            if path in unchanged_paths:
                # Preserve both the CodeFile ID and its CodeChunk rows.
                file_rows[path] = old_files_by_path[path]
                continue

            if path in added_paths:
                file_row = CodeFile(
                    repository_id=repository.id,
                    path=path,
                )
                db.add(file_row)

            else:
                # Modified file: preserve its CodeFile ID.
                file_row = old_files_by_path[path]

                db.query(CodeSymbol).filter(
                    CodeSymbol.code_file_id == file_row.id
                ).delete(synchronize_session=False)

                # Chunks are stale because their source content changed.
                deleted_count = (
                    db.query(CodeChunk)
                    .filter(CodeChunk.code_file_id == file_row.id)
                    .delete(synchronize_session=False)
                )
                chunks_deleted_for_modified_files += deleted_count

            _update_file_metrics(
                file_row=file_row,
                source_file=source_file,
                analysis=analysis,
            )

            file_rows[path] = file_row

        db.flush()

        # 7. Insert symbols and chunks for new and modified files.

        symbol_count = 0
        chunks_created = 0

        changed_paths = added_paths | modified_paths

        for path in changed_paths:
            file_row = file_rows[path]
            analysis = analyses.get(path)

            # Insert extracted symbols.
            symbol_count += _insert_symbols(
                db=db,
                file_row=file_row,
                analysis=analysis,
            )

            # Generate and persist chunks.
            chunks_created += persist_code_chunks(
                db=db,
                file_row=file_row,
                analysis=analysis,
                commit_sha=retrieval.commit_sha,
            )

        # 8. Recreate dependency edges.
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

        # 9. Update index state and job result.
        completed_at = utc_now()

        state.indexed_commit_sha = retrieval.commit_sha
        state.status = "completed"
        state.error_message = None
        state.completed_at = completed_at

        job.status = "completed"
        job.files_total = len(retrieval.files)
        job.files_processed = len(retrieval.files)
        job.files_failed = 0
        job.files_skipped = len(retrieval.files) - len(analyses)
        job.chunks_deleted = (
            chunks_deleted + chunks_deleted_for_modified_files
        )
        job.completed_at = completed_at
        job.error_message = None

        # Chunk creation and embedding are implemented in later steps.
        # These counters remain unchanged here.

        db.commit()

        summary = {
            "job_id": str(job.id),
            "repository_id": repository.id,
            "repository": retrieval.repository,
            "requested_ref": retrieval.requested_ref,
            "commit_sha": retrieval.commit_sha,
            "files_total": len(retrieval.files),
            "files_added": len(added_paths),
            "files_modified": len(modified_paths),
            "files_unchanged": len(unchanged_paths),
            "files_deleted": len(deleted_paths),
            "files_skipped": len(retrieval.files) - len(analyses),
            "symbols_created": symbol_count,
            "dependencies_created": dependency_count,
            "chunks_created": chunks_created,
            "chunks_deleted": (
                chunks_deleted + chunks_deleted_for_modified_files
            ),
            "unresolved_import_count": sum(
                len(items)
                for items in graph.unresolved_imports.values()
            ),
            "status": job.status,
        }

        logger.info(
            "Repository ingestion completed: job_id=%s repository_id=%s",
            job.id,
            repository.id,
        )

        return summary

    except Exception as exc:
        db.rollback()

        logger.exception(
            "Repository ingestion failed: job_id=%s",
            job_id,
        )

        failure_time = utc_now()

        try:
            failed_job = (
                db.query(RepositoryIndexJob)
                .filter(RepositoryIndexJob.id == job_id)
                .first()
            )

            failed_state = (
                db.query(CodeIndexState)
                .filter(
                    CodeIndexState.repository_id == repository.id
                )
                .first()
            )

            if failed_job is not None:
                failed_job.status = "failed"
                failed_job.error_message = str(exc)[:4000]
                failed_job.completed_at = failure_time

            if failed_state is not None:
                failed_state.status = "failed"
                failed_state.error_message = str(exc)[:4000]
                failed_state.completed_at = failure_time

            db.commit()

        except Exception:
            db.rollback()
            logger.exception(
                "Could not persist ingestion failure state: job_id=%s",
                job_id,
            )

        raise 