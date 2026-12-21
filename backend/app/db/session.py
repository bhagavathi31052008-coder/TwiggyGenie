import os

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import NullPool

from app.core.config import get_settings


class Base(DeclarativeBase):
    pass


settings = get_settings()
database_url = settings.database_url
if database_url.startswith("postgres://"):
    database_url = "postgresql+psycopg://" + database_url.removeprefix("postgres://")
elif database_url.startswith("postgresql://"):
    database_url = "postgresql+psycopg://" + database_url.removeprefix("postgresql://")
url = make_url(database_url)
is_serverless = os.getenv("VERCEL") == "1"
is_transaction_pooler = url.port == 6543
connect_args = {}
if url.drivername.startswith("sqlite"):
    connect_args["check_same_thread"] = False
elif url.drivername.startswith("postgresql"):
    query = dict(url.query)
    if is_serverless or is_transaction_pooler:
        query.setdefault("sslmode", "require")
    if is_serverless or is_transaction_pooler:
        # Supabase's shared transaction pooler does not support prepared statements.
        connect_args["prepare_threshold"] = None
        url = url.set(query=query)
    database_url = url.render_as_string(hide_password=False)

# Serverless requests must not keep a per-instance SQLAlchemy connection pool.
engine = create_engine(database_url, connect_args=connect_args,
                       poolclass=NullPool if is_serverless or is_transaction_pooler else None,
                       pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
