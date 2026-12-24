
from pydantic import BaseModel, Field


class RepositoryImportRequest(BaseModel):
    github_repo_id: int = Field(gt=0)
