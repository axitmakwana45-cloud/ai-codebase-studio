from sqlalchemy import create_engine
from sqlalchemy.orm import Session,sessionmaker
from collections.abc import Generator
from app.core.settings import get_settings

settings = get_settings()

engine = create_engine(
    url = settings.DATABASE_URL,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=10,
)

session_local = sessionmaker(
    bind=engine,
    class_=Session,
    autoflush=False,
    expire_on_commit=False,
)

def get_db() -> Generator[Session,None,None]:

    db = session_local()

    try:
        yield db

    finally:
        db.close()