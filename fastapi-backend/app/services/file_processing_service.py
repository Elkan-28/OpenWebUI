"""Parse → clean → chunk → (optional) embed → persist `FileChunk` rows."""

from __future__ import annotations

from typing import List, Optional, Tuple

from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database.models import FileChunk, FileRecord
from app.services.chunking_service import chunk_text
from app.services.embedding_service import embed_texts, serialize_embedding
from app.utils.document_parser import parse_document
from app.utils.logger import get_logger
from app.utils.text_clean import clean_text

log = get_logger(__name__)


class FileProcessingService:
    def __init__(self, settings: Optional[Settings] = None):
        self.settings = settings or get_settings()

    def extract_raw(self, rec: FileRecord) -> Tuple[str, Optional[str]]:
        from pathlib import Path

        path = Path(rec.path)
        if not path.is_file():
            return "", "stored file missing on disk"
        data = path.read_bytes()
        return parse_document(rec.filename, data, self.settings.MAX_PARSED_CHARS_PER_FILE)

    async def process_file_record(
        self,
        db: Session,
        file_id: str,
        *,
        re_embed: bool = True,
    ) -> FileRecord:
        rec = db.query(FileRecord).filter(FileRecord.id == file_id).first()
        if not rec:
            raise ValueError("file not found")

        raw, err = self.extract_raw(rec)
        if err:
            rec.parse_error = err
            rec.parsed_content = raw or None
            db.commit()
            db.refresh(rec)
            return rec

        cleaned = clean_text(raw)
        rec.parsed_content = cleaned
        rec.parse_error = None
        db.query(FileChunk).filter(FileChunk.file_id == file_id).delete()

        chunks = chunk_text(
            cleaned,
            chunk_size=self.settings.RAG_CHUNK_SIZE,
            chunk_overlap=self.settings.RAG_CHUNK_OVERLAP,
        )

        texts = [c[0] for c in chunks]
        emb_list: List[Optional[List[float]]] = [None] * len(texts)

        if re_embed and self.settings.EMBEDDING_ENABLED and texts:
            bs = max(1, self.settings.EMBEDDING_BATCH_SIZE)
            offset = 0
            while offset < len(texts):
                batch = texts[offset : offset + bs]
                vecs = await embed_texts(batch, self.settings)
                if vecs and len(vecs) == len(batch):
                    for i, v in enumerate(vecs):
                        emb_list[offset + i] = v
                else:
                    log.warning(
                        "embedding batch failed or size mismatch at offset=%s", offset
                    )
                offset += bs

        for idx, ((text, c_start, c_end), emb) in enumerate(zip(chunks, emb_list)):
            row = FileChunk(
                file_id=file_id,
                position=idx,
                content=text,
                char_start=c_start,
                char_end=c_end,
                embedding_json=serialize_embedding(emb),
            )
            db.add(row)

        db.commit()
        db.refresh(rec)
        log.info("RAG chunks written file_id=%s count=%s", file_id, len(chunks))
        return rec
