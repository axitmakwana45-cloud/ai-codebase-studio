
from sqlalchemy import (
    Boolean,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class CodeSymbol(Base):
    __tablename__ = "code_symbols"

    __table_args__ = (
        UniqueConstraint(
            "code_file_id",
            "symbol_id",
            name="uq_code_symbol_file_symbol",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    code_file_id: Mapped[int] = mapped_column(
        ForeignKey("code_files.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    symbol_id: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    qualified_name: Mapped[str] = mapped_column(String(1024), nullable=False)
    signature: Mapped[str] = mapped_column(Text, nullable=False)

    start_line: Mapped[int] = mapped_column(Integer, nullable=False)
    end_line: Mapped[int] = mapped_column(Integer, nullable=False)

    decorators: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    parameters: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    return_annotation: Mapped[str | None] = mapped_column(Text)
    parent_name: Mapped[str | None] = mapped_column(String(1024))
    is_async: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
