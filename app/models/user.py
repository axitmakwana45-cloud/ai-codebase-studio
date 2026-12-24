from sqlalchemy import String,DateTime,func
from sqlalchemy.orm import Mapped,mapped_column
from app.db.base import Base
import datetime

class Usermodel(Base):

    __tablename__ = "usermodel"
    id : Mapped[int] = mapped_column(primary_key=True)
    github_id: Mapped[int] = mapped_column(unique=True, index=True)
    github_login: Mapped[str] = mapped_column(String(100))
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    avatar_url: Mapped[str | None]
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=func.now())

    