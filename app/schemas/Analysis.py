from pydantic import BaseModel,Field

class AnalysisCreateRequest(BaseModel):
    ref: str | None = Field(
        default=None,
        min_length=1,
        max_length=255,
    )