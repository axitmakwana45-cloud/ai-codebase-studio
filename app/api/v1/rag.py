

from fastapi import APIRouter,Depends,HTTPException,status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.repository import Repository
from app.models.user import Usermodel
from app.schemas.rag import (
    RAGRetrieveRequest,
    ContextBuildResponse
)

from app.services.rag.hybrid_search import HybridSearchService
from app.services.rag.factories import get_reranker
from app.services.rag.context_builder import ContextBuilder
from app.services.rag.retrieval_pipeline import RetrievalPipeline

router = APIRouter(
    prefix="/rag",
    tags=["RAG"],
)



@router.post(
    "/retrieve",
    response_model=ContextBuildResponse,
    status_code=status.HTTP_200_OK,
)
async def retrieve_repository_context(
    request : RAGRetrieveRequest,
    db : Session = Depends(get_db),
    current_user : Usermodel = Depends(get_current_user)
)-> ContextBuildResponse:
    """
    Retrieve relevant repository code and assemble.
    context with source references for the LLM.
    """

    repository = (
        db.query(Repository)
        .filter(
            Repository.id == request.repository_id,
            Repository.user_id == current_user.id,
        ).first()
    )

    if repository is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repository not found"
        )

    query = request.query.strip()

    if not query:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Query must not be empty."
        )

    hybrid_search = HybridSearchService(
        db=db,
    )

    reranker = get_reranker()

    context_builder = ContextBuilder()

    pipeline = RetrievalPipeline(
        db=db,
        hybrid_search=hybrid_search,
        reranker=reranker,
        context_builder=context_builder,
    )

    try:
        # 4. Retrieve and assemble context.
        result = await pipeline.retrieve(
            repository_id=repository.id,
            query=query,
            top_k=request.top_k,
        )

        return result

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    finally:
        # Close the semantic-search client created
        # by this request.
        await hybrid_search.close()


