
from sqlalchemy import (
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class CodeDependency(Base):
    __tablename__ = "code_dependencies"

    __table_args__ = (
        UniqueConstraint(
            "source_file_id",
            "target_file_id",
            "import_statement",
            name="uq_code_dependency_edge",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    source_file_id: Mapped[int] = mapped_column(
        ForeignKey("code_files.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    target_file_id: Mapped[int] = mapped_column(
        ForeignKey("code_files.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    import_statement: Mapped[str] = mapped_column(Text, nullable=False)
    line_number: Mapped[int | None] = mapped_column(Integer)
