from fastapi import FastAPI, Depends
from sqlalchemy.orm import Session

from app.api.v1.auth import (
    router as auth_router,
)

from app.db.session import get_db

from app.api.v1.github_repositories import (
    router as github_router,
)

from app.api.routes.github_webhooks import (
    router as github_webhooks_router,
)

from app.api.v1.code_intelligence import (
    router as code_intelligence_router,
)

from app.api.v1.rag import (
    router as rag_router,
)

from app.api.v1.vector_sync import (
    router as vector_sync_router,
)

from app.api.v1.ai_configuration import (
    router as ai_config_router,
)

from app.api.v1.agent_chat import (
    router as agent_chat_router,
)
from app.api.v1.agent_plan import (
    router as agent_plan_router,
)
from app.api.v1.agent_patch import (
    router as agent_patch_router,
)
from app.api.v1.agent_execution import (
    router as agent_execution_router,
)
from app.api.v1.agent_approval import (
    router as agent_approval_router,
)
import app.db.__init__

from app.db.base import Base
from app.db.session import engine


app = FastAPI()


# ==========================================
# API routers
# ==========================================

app.include_router(
    auth_router,
    prefix="/api/v1",
)

app.include_router(
    github_router,
    prefix="/api/v1",
)

app.include_router(
    github_webhooks_router,
    prefix="/api/v1",
)

app.include_router(
    rag_router,
    prefix="/api/v1",
)

app.include_router(
    vector_sync_router,
    prefix="/api/v1",
)

app.include_router(
    code_intelligence_router,
    prefix="/api/v1",
)

app.include_router(
    ai_config_router,
    prefix="/api/v1",
)

app.include_router(
    agent_chat_router,
    prefix="/api/v1",
)
app.include_router(
    agent_plan_router,
    prefix="/api/v1",
)
app.include_router(
    agent_patch_router,
    prefix="/api/v1",
)
app.include_router(
    agent_execution_router,
    prefix="/api/v1",
)
app.include_router(
    agent_approval_router,
    prefix="/api/v1"
)
# ==========================================
# Home endpoint
# ==========================================

@app.get("/")
def home(
    db: Session = Depends(get_db),
):

    return {
        "message": "AI Codebase Studio API",
        "database_dependency": "configured",
    }


def greet(name: str) -> str:

    return f"Hello {name}"


class UserService:

    def get_user(self, user_id: int):

        return user_id