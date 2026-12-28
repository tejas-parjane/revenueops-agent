from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import settings

is_sqlite = settings.database_url.startswith("sqlite")
connect_args: dict[str, object] = (
    {"check_same_thread": False}
    if is_sqlite
    else {
        "connect_timeout": settings.db_connect_timeout_seconds,
        "keepalives": 1,
        "keepalives_idle": 30,
        "keepalives_interval": 10,
        "keepalives_count": 3,
    }
)
engine_options: dict[str, object] = {"pool_pre_ping": True, "connect_args": connect_args}
if not is_sqlite:
    # Recycle idle connections before serverless/scale-to-zero Postgres proxies drop them.
    engine_options["pool_recycle"] = 240

engine = create_engine(settings.database_url, **engine_options)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
