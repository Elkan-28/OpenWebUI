"""Best-effort SQLite ALTER for existing DBs (idempotent)."""

from sqlalchemy import text

from app.database.models import FileChunk, get_engine


def run_sqlite_migrations() -> None:
    if not str(get_engine().url).startswith("sqlite"):
        return
    stmts = [
        "ALTER TABLE files ADD COLUMN parsed_content TEXT",
        "ALTER TABLE files ADD COLUMN parse_error VARCHAR(1024)",
        "ALTER TABLE threads ADD COLUMN openwebui_chat_id VARCHAR(64)",
        "ALTER TABLE threads ADD COLUMN chat_json TEXT",
    ]
    # file_chunks is created by SQLAlchemy metadata on new installs; existing DBs get CREATE IF NOT EXISTS via raw SQL below
    with get_engine().begin() as conn:
        for sql in stmts:
            try:
                conn.execute(text(sql))
            except Exception:
                pass
    FileChunk.__table__.create(bind=get_engine(), checkfirst=True)
