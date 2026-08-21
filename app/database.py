import os

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine


load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL is not configured.")

engine: Engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
)


def create_text_to_sql_engine(database_url: str) -> Engine:
    """Build the isolated, bounded pool used only by Safe SQL execution."""

    if not database_url:
        raise ValueError("database_url must not be empty")
    return create_engine(
        database_url,
        pool_pre_ping=True,
        pool_size=4,
        max_overflow=0,
    )


def check_database_connection() -> bool:
    """Return True when PostgreSQL accepts a simple query."""

    with engine.connect() as connection:
        result = connection.execute(text("SELECT 1"))
        return result.scalar_one() == 1
