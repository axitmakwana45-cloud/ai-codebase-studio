from fastapi import APIRouter,Depends,HTTPException,Query,status
from sqlalchemy.orm import Session
from sqlalchemy.orm import aliased
from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.oauth_account import OAuthAccount
from app.models.repository import Repository
from app.models.user import Usermodel
from app.services.github.client import GitHubAPIError,GitHubClient
from app.models.code_index_state import CodeIndexState
from app.models.code_file import CodeFile
from app.models.code_symbol import CodeSymbol
from app.models.code_dependency import CodeDependency
from app.models.repository_analysis import RepositoryAnalysis
from app.services.code_intelligence.source_service import (
    SourceRetrievalError,
    retrieve_repository_sources,
)
from app.schemas.Analysis import AnalysisCreateRequest
from app.workers.tasks import run_repository_analysis
import logging

logger = logging.getLogger(__name__)
router = APIRouter(
    prefix="/code_intelligence",
    tags=["code intelligence"],
)

@router.get("/repositories/{repository_id}/sources")
async def get_repository_sources(
    repository_id : int,
    ref : str | None = Query(default=None,min_length=1,max_length=250),
    current_user : Usermodel = Depends(get_current_user),
    db : Session = Depends(get_db),
):
    # 1. Verify that the repository belongs to the logged-in user.
    repository = (
        db.query(Repository)
        .filter(
            Repository.id == repository_id,
            Repository.user_id == current_user.id,
        )
        .first()
    )

    if repository is None:
        raise HTTPException(
            status_code=404,
            detail="Repository not found.",
        )

    # 2. Select the requested Git reference or default branch.
    selected_ref = ref or repository.default_branch

    if not selected_ref:
        raise HTTPException(
            status_code=409,
            detail="Repository has no default branch. Provide ref explicitly.",
        )

    # 3. Retrieve the user's existing GitHub OAuth token.
    oauth_account = (
        db.query(OAuthAccount)
        .filter(
            OAuthAccount.user_id == current_user.id,
            OAuthAccount.provider == "github",
        )
        .first()
    )

    if oauth_account is None or not oauth_account.access_token:
        raise HTTPException(
            status_code=409,
            detail="GitHub account is not connected.",
        )

    try:
        async with GitHubClient(oauth_account.access_token) as client:
            result = await retrieve_repository_sources(
                client=client,
                owner=repository.owner,
                repo=repository.name,
                ref=selected_ref,
            )

    except GitHubAPIError as exc:
        if exc.status_code == 401:
            raise HTTPException(
                status_code=401,
                detail="GitHub authorization failed. Reconnect your GitHub account.",
            ) from exc

        if exc.status_code == 403:
            raise HTTPException(
                status_code=429,
                detail="GitHub access was denied or rate-limited. Try again later.",
            ) from exc

        if exc.status_code == 404:
            raise HTTPException(
                status_code=404,
                detail="GitHub repository, branch, or commit was not found.",
            ) from exc

        raise HTTPException(
            status_code=502,
            detail="GitHub API request failed.",
        ) from exc

    except SourceRetrievalError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    # 5. Return metadata, not the complete source-code contents.
    return {
        "repository_id": repository.id,
        "repository": result.repository,
        "requested_ref": result.requested_ref,
        "commit_sha": result.commit_sha,
        "tree_sha": result.tree_sha,
        "file_count": len(result.files),
        "truncated": result.truncated,
        "skipped": result.skipped,
        "files": [
            {
                "path": source_file.path,
                "blob_sha": source_file.blob_sha,
                "size": source_file.size,
                "language_hint": source_file.language_hint,
            }
            for source_file in result.files
        ],
    }


def _queue_repository_analysis(
    repository: Repository,
    requested_ref: str,
    db: Session,
):
    existing = (
        db.query(RepositoryAnalysis)
        .filter(
            RepositoryAnalysis.repository_id == repository.id,
            RepositoryAnalysis.requested_ref == requested_ref,
            RepositoryAnalysis.status.in_(["queued", "running"]),
        )
        .order_by(RepositoryAnalysis.id.desc())
        .first()
    )

    if existing is not None:
        return {
            "analysis_id": existing.id,
            "repository_id": repository.id,
            "requested_ref": existing.requested_ref,
            "status": existing.status,
            "message": "An analysis for this ref is already in progress.",
        }

    analysis = RepositoryAnalysis(
        repository_id=repository.id,
        requested_ref=requested_ref,
        status="queued",
    )
    db.add(analysis)
    db.commit()
    db.refresh(analysis)

    try:
        task = run_repository_analysis.delay(analysis.id)
    except Exception as exc:
        analysis.status = "failed"
        analysis.error_message = "Could not enqueue analysis job."
        db.commit()
        logger.exception("Could not enqueue analysis job")
        raise HTTPException(
            status_code=503,
            detail="Could not queue analysis. Check Redis and Celery.",
        ) from exc

    return {
        "analysis_id": analysis.id,
        "repository_id": repository.id,
        "requested_ref": requested_ref,
        "status": "queued",
        "task_id": task.id,
        "message": "Analysis job queued successfully.",
    }


@router.post(
    "/repositories/{repository_id}/index",
    status_code=status.HTTP_202_ACCEPTED,
)
def index_repository_endpoint(
    repository_id: int,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user),
):
    repository = (
        db.query(Repository).filter(
            Repository.id == repository_id,
            Repository.user_id == current_user.id,
        ).first()
    )

    if repository is None:
        raise HTTPException(
            status_code=404,
            detail="Repository not found. "
        )

    requested_ref = repository.default_branch
    if not requested_ref:
        raise HTTPException(
            status_code=400,
            detail="Repository has no default branch; provide a ref.",
        )

    return _queue_repository_analysis(
        repository=repository,
        requested_ref=requested_ref,
        db=db,
    )

    
@router.get("/repositories/{repository_id}/index/status")
def get_index_status(
    repository_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    repository = (
        db.query(Repository)
        .filter(
            Repository.id == repository_id,
            Repository.user_id == current_user.id,
        )
        .first()
    )

    if repository is None:
        raise HTTPException(
            status_code=404,
            detail="Repository not found.",
        )

    state = (
        db.query(CodeIndexState)
        .filter(
            CodeIndexState.repository_id == repository_id
        )
        .first()
    )

    if state is None:
        return {
            "repository_id": repository_id,
            "status": "not_indexed",
            "indexed_commit_sha": None,
            "completed_at": None,
            "error_message": None,
            "file_count": 0,
            "symbol_count": 0,
            "dependency_count": 0,
        }

    file_count = (
        db.query(CodeFile)
        .filter(CodeFile.repository_id == repository_id)
        .count()
    )

    symbol_count = (
        db.query(CodeSymbol)
        .join(CodeFile, CodeSymbol.code_file_id == CodeFile.id)
        .filter(CodeFile.repository_id == repository_id)
        .count()
    )

    dependency_count = (
        db.query(CodeDependency)
        .join(
            CodeFile,
            CodeDependency.source_file_id == CodeFile.id,
        )
        .filter(CodeFile.repository_id == repository_id)
        .count()
    )

    return {
        "repository_id": repository_id,
        "status": state.status,
        "indexed_commit_sha": state.indexed_commit_sha,
        "completed_at": state.completed_at,
        "error_message": state.error_message,
        "file_count": file_count,
        "symbol_count": symbol_count,
        "dependency_count": dependency_count,
    }


@router.get("/repositories/{repository_id}/index/files")
def list_indexed_files(
    repository_id : int,
    page : int = Query(1,ge=1),
    per_page : int = Query(20,ge=1,le=100),
    language : str | None = Query(None),
    db : Session = Depends(get_db),
    current_user = Depends(get_current_user),
):
    repository = (
        db.query(Repository).filter(
            Repository.id == repository_id,
            Repository.user_id == current_user.id,
        ).first()
    )
    if repository is None:
        raise HTTPException(
            status_code=404,
            detail = "Repository not found. ",
        )

    query = db.query(CodeFile).filter(
        CodeFile.repository_id == repository_id
    )

    if language:
        query = query.filter(
            CodeFile.language.ilike(language.strip())
        )

    total = query.count()
    print(total)

    files = (
        query.order_by(CodeFile.path.asc())
        .offset((page-1) * per_page)\
        .limit(per_page)
        .all()
    )

    return {
        "repository_id": repository_id,
        "page": page,
        "per_page": per_page,
        "total": total,
        "total_pages": (total + per_page - 1) // per_page,
        "files": [
            {
                "id": file.id,
                "path": file.path,
                "language": file.language,
                "content_hash": file.content_hash,
                "blob_sha": file.blob_sha,
                "metrics": {
                    "total_lines": file.total_lines,
                    "blank_lines": file.blank_lines,
                    "comment_lines": file.comment_lines,
                    "code_lines": file.code_lines,
                    "function_count": file.function_count,
                    "class_count": file.class_count,
                    "average_cyclomatic_complexity": (
                        file.average_cyclomatic_complexity
                    ),
                    "max_cyclomatic_complexity": (
                        file.max_cyclomatic_complexity
                    ),
                    "has_syntax_errors": file.has_syntax_errors,
                },
                "indexed_at": file.indexed_at,
            }
            for file in files
        ],
    }

@router.get("/repositories/{repository_id}/index/files/{file_id}")
def get_idexed_file_details(
    repository_id : int,
    file_id : int,
    db : Session = Depends(get_db),
    current_user = Depends(get_current_user)
):
    repository = (
        db.query(Repository)
        .filter(
            Repository.id == repository_id,
            Repository.user_id == current_user.id
        ).first()
    )

    if repository is None:
        raise HTTPException(
            status_code=404,
            detail="Repository not found. ",
        )

    file = (
        db.query(CodeFile)
        .filter(
            CodeFile.id == file_id,
            CodeFile.repository_id == repository_id
        ).first()
    )

    symbol_count = (
        db.query(CodeSymbol)
        .filter(CodeSymbol.code_file_id == file.id)
        .count()
    )

    return {
        "repository_id": repository_id,
        "file": {
            "id": file.id,
            "path": file.path,
            "language": file.language,
            "content_hash": file.content_hash,
            "blob_sha": file.blob_sha,
            "metrics": {
                "total_lines": file.total_lines,
                "blank_lines": file.blank_lines,
                "comment_lines": file.comment_lines,
                "code_lines": file.code_lines,
                "function_count": file.function_count,
                "class_count": file.class_count,
                "average_cyclomatic_complexity": (
                    file.average_cyclomatic_complexity
                ),
                "max_cyclomatic_complexity": (
                    file.max_cyclomatic_complexity
                ),
                "has_syntax_errors": file.has_syntax_errors,
            },
            "symbol_count": symbol_count,
            "indexed_at": file.indexed_at,
        },
    }

@router.get("/repositories/{repository_id}/index/files/{file_id}/symbols")
def list_indexed_file_symbols(
    repository_id : int,
    file_id : int,
    page : int = Query(1,ge=1),
    per_page : int = Query(50,ge=1,le=100),
    kind : str | None = Query(None),
    search : str | None = Query(None),
    db : Session = Depends(get_db),
    current_user = Depends(get_current_user),
):
    repository = (
        db.query(Repository)
        .filter(
            Repository.id == repository_id,
            Repository.user_id == current_user.id,
        )
        .first()
    )

    if repository is None:
        raise HTTPException(
            status_code=404,
            detail="Repository not found. "
        )

    file = (
        db.query(CodeFile)
        .filter(
            CodeFile.id == file_id,
            CodeFile.repository_id == repository_id,
        ).first()
    )

    if file is None:
        raise HTTPException(
            status_code=404,
            detail="indexed file not found.",
        )

    query = db.query(CodeSymbol).filter(
        CodeSymbol.code_file_id == file.id
    )

    if kind:
        query = query.filter(
            CodeSymbol.kind.ilike(kind.strip())
        )

    if search:
        query = query.filter(
            CodeSymbol.name.ilike(f"%{search.strip()}%")
        )

    total = query.count()

    symbols = (
        query.order_by(
            CodeSymbol.start_line.asc(),
            CodeSymbol.name.asc(),
        )
        .offset((page-1)*per_page)
        .limit(per_page)
        .all()
    )


    return {
        "repository_id": repository_id,
        "file_id": file_id,
        "file_path": file.path,
        "page": page,
        "per_page": per_page,
        "total": total,
        "total_pages": (total + per_page - 1) // per_page,
        "symbols": [
            {
                "symbol_id": symbol.symbol_id,
                "kind": symbol.kind,
                "name": symbol.name,
                "qualified_name": symbol.qualified_name,
                "signature": symbol.signature,
                "start_line": symbol.start_line,
                "end_line": symbol.end_line,
                "decorators": symbol.decorators,
                "parameters": symbol.parameters,
                "return_annotation": symbol.return_annotation,
                "parent_name": symbol.parent_name,
                "is_async": symbol.is_async,
            }
            for symbol in symbols
        ],
    }

@router.get(
    "/repositories/{repository_id}/index/symbols/search"
)
def search_repository_symbols(
    repository_id: int,
    search: str = Query(..., min_length=1, max_length=200),
    kind: str | None = Query(None),
    language: str | None = Query(None),
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    # Verify repository ownership.
    repository = (
        db.query(Repository)
        .filter(
            Repository.id == repository_id,
            Repository.user_id == current_user.id,
        )
        .first()
    )

    if repository is None:
        raise HTTPException(
            status_code=404,
            detail="Repository not found.",
        )

    # Search symbols belonging to this repository.
    query = (
        db.query(CodeSymbol, CodeFile)
        .join(
            CodeFile,
            CodeSymbol.code_file_id == CodeFile.id,
        )
        .filter(CodeFile.repository_id == repository_id)
        .filter(
            CodeSymbol.name.ilike(f"%{search.strip()}%")
        )
    )

    if kind:
        query = query.filter(
            CodeSymbol.kind.ilike(kind.strip())
        )

    if language:
        query = query.filter(
            CodeFile.language.ilike(language.strip())
        )

    total = query.count()

    results = (
        query.order_by(
            CodeSymbol.name.asc(),
            CodeFile.path.asc(),
            CodeSymbol.start_line.asc(),
        )
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )

    return {
        "repository_id": repository_id,
        "search": search,
        "kind": kind,
        "language": language,
        "page": page,
        "per_page": per_page,
        "total": total,
        "total_pages": (total + per_page - 1) // per_page,
        "results": [
            {
                "symbol_id": symbol.symbol_id,
                "kind": symbol.kind,
                "name": symbol.name,
                "qualified_name": symbol.qualified_name,
                "signature": symbol.signature,
                "file_id": file.id,
                "file_path": file.path,
                "language": file.language,
                "start_line": symbol.start_line,
                "end_line": symbol.end_line,
                "is_async": symbol.is_async,
            }
            for symbol, file in results
        ],
    }

@router.get("/repositories/{repository_id}/index/files/{file_id}/dependencies")
def get_file_dependencies(
    repository_id : int,
    file_id : int,
    db : Session = Depends(get_db),
    current_user = Depends(get_current_user),
):
    repository = (
        db.query(Repository)
        .filter(
            Repository.id == repository_id,
            Repository.user_id == current_user.id,
        ).first()
    )

    if repository is None:
        raise HTTPException(
            status_code=404,
            detail="Repository not found.",
        )

    file = (
        db.query(CodeFile)
        .filter(
            CodeFile.id == file_id,
            CodeFile.repository_id == repository_id,
        ).first()
    )

    if file is None:
        raise HTTPException(
            status_code=404,
            detail="Indexed file not found.",
        )
    target_file = aliased(CodeFile)

    rows = (
        db.query(CodeDependency, target_file)
        .join(
            target_file,
            CodeDependency.target_file_id == target_file.id,
        )
        .filter(CodeDependency.source_file_id == file.id)
        .order_by(target_file.path.asc())
        .all()
    )

    return {
        "repository_id": repository_id,
        "file_id": file.id,
        "file_path": file.path,
        "dependency_count": len(rows),
        "dependencies": [
            {
                "file_id": target.id,
                "file_path": target.path,
                "language": target.language,
                "import_statement": dependency.import_statement,
                "line_number": dependency.line_number,
            }
            for dependency, target in rows
        ],
    }

@router.get("/repositories/{repository_id}/index/files/{file_id}/dependents")
def get_file_dependents(
    repository_id : int,
    file_id : int,
    db : Session = Depends(get_db),
    current_user = Depends(get_current_user)
):
    repository = (
        db.query(Repository)
        .filter(
            Repository.id == repository_id,
            Repository.user_id == current_user.id,
        ).first()
    )

    if repository is None:
        raise HTTPException(
            status_code=404,
            detail = "Repository not found. "
        )
    file = (
        db.query(CodeFile)
        .filter(
            CodeFile.id == file_id,
            CodeFile.repository_id == repository_id,
        ).first()
    )

    if file is None:
        raise HTTPException(
            status_code=404,
            detail="Indexed file not found. "
        )

    source_file = aliased(CodeFile)

    rows = (
        db.query(CodeDependency, source_file)
        .join(
            source_file,
            CodeDependency.source_file_id == source_file.id,
        )
        .filter(CodeDependency.target_file_id == file.id)
        .order_by(source_file.path.asc())
        .all()
    )

    return {
        "repository_id": repository_id,
        "file_id": file.id,
        "file_path": file.path,
        "dependent_count": len(rows),
        "dependents": [
            {
                "file_id": source.id,
                "file_path": source.path,
                "language": source.language,
                "import_statement": dependency.import_statement,
                "line_number": dependency.line_number,
            }
            for dependency, source in rows
        ],
    }


@router.post(
    "/repositories/{repository_id}/analyses",
    status_code=status.HTTP_202_ACCEPTED,
)
def create_repository_analysis(
    repository_id: int,
    payload: AnalysisCreateRequest,
    db: Session = Depends(get_db),
    current_user: Usermodel = Depends(get_current_user),
):
    repository = (
        db.query(Repository)
        .filter(
            Repository.id == repository_id,
            Repository.user_id == current_user.id,
        )
        .first()
    )

    if repository is None:
        raise HTTPException(
            status_code=404,
            detail="Repository not found.",
        )

    requested_ref = payload.ref or repository.default_branch

    if not requested_ref:
        raise HTTPException(
            status_code=400,
            detail="Repository has no default branch; provide a ref.",
        )

    return _queue_repository_analysis(
        repository=repository,
        requested_ref=requested_ref,
        db=db,
    )


@router.get(
    "/repositories/{repository_id}/analyses/{analysis_id}",
)
def get_repository_analysis_status(
    repository_id: int,
    analysis_id: int,
    db: Session = Depends(get_db),
    current_user: Usermodel = Depends(get_current_user),
):
    # Verify that the repository belongs to the logged-in user.
    repository = (
        db.query(Repository)
        .filter(
            Repository.id == repository_id,
            Repository.user_id == current_user.id,
        )
        .first()
    )

    if repository is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repository not found.",
        )

    # Find the analysis belonging to this repository.
    analysis = (
        db.query(RepositoryAnalysis)
        .filter(
            RepositoryAnalysis.id == analysis_id,
            RepositoryAnalysis.repository_id == repository_id,
        )
        .first()
    )

    if analysis is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repository analysis not found.",
        )

    return {
        "analysis_id": analysis.id,
        "repository_id": analysis.repository_id,
        "requested_ref": analysis.requested_ref,
        "status": analysis.status,
        "indexed_commit_sha": analysis.indexed_commit_sha,
        "result_summary": analysis.result_summary,
        "error_message": analysis.error_message,
        "created_at": analysis.created_at,
        "started_at": analysis.started_at,
        "completed_at": analysis.completed_at,
    }
