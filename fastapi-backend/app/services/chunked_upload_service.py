"""Reassemble large uploads from ordered parts on disk."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from app.config import Settings, get_settings
from app.utils.logger import get_logger

log = get_logger(__name__)


class ChunkedUploadService:
    def __init__(self, settings: Optional[Settings] = None):
        self.settings = settings or get_settings()
        self.root = Path(self.settings.CHUNK_UPLOAD_STAGING_DIR)
        self.root.mkdir(parents=True, exist_ok=True)

    def _session_dir(self, upload_id: str) -> Path:
        return self.root / upload_id

    def _meta_path(self, upload_id: str) -> Path:
        return self._session_dir(upload_id) / "_meta.json"

    def create_session(
        self,
        filename: str,
        content_type: Optional[str] = None,
        expected_parts: Optional[int] = None,
    ) -> str:
        uid = str(uuid.uuid4())
        d = self._session_dir(uid)
        d.mkdir(parents=True)
        meta = {
            "filename": filename,
            "content_type": content_type,
            "expected_parts": expected_parts,
            "created_at": datetime.utcnow().isoformat(),
        }
        self._meta_path(uid).write_text(json.dumps(meta), encoding="utf-8")
        return uid

    def write_part(self, upload_id: str, part_index: int, data: bytes) -> None:
        d = self._session_dir(upload_id)
        if not d.is_dir():
            raise FileNotFoundError("upload session not found")
        max_b = self.settings.CHUNK_UPLOAD_MAX_PART_MB * 1024 * 1024
        if len(data) > max_b:
            raise ValueError(f"part exceeds {self.settings.CHUNK_UPLOAD_MAX_PART_MB} MB")
        (d / f"part_{part_index:08d}").write_bytes(data)

    def _list_parts(self, upload_id: str) -> List[Path]:
        d = self._session_dir(upload_id)
        parts = sorted(d.glob("part_*"))
        return [p for p in parts if p.is_file()]

    def assemble(self, upload_id: str) -> Tuple[bytes, str, Optional[str]]:
        d = self._session_dir(upload_id)
        if not d.is_dir():
            raise FileNotFoundError("upload session not found")
        meta_path = self._meta_path(upload_id)
        if not meta_path.is_file():
            raise FileNotFoundError("upload metadata missing")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        filename = meta.get("filename") or "upload.bin"
        content_type = meta.get("content_type")
        blobs = [p.read_bytes() for p in self._list_parts(upload_id)]
        return b"".join(blobs), filename, content_type

    def cleanup_session(self, upload_id: str) -> None:
        d = self._session_dir(upload_id)
        if d.is_dir():
            for p in d.iterdir():
                try:
                    p.unlink()
                except OSError:
                    pass
            try:
                d.rmdir()
            except OSError:
                pass

    def expire_stale_sessions(self) -> int:
        ttl = timedelta(minutes=self.settings.CHUNK_UPLOAD_SESSION_TTL_MIN)
        now = datetime.utcnow()
        removed = 0
        for child in self.root.iterdir():
            if not child.is_dir():
                continue
            meta = child / "_meta.json"
            if not meta.is_file():
                continue
            try:
                data = json.loads(meta.read_text(encoding="utf-8"))
                created = datetime.fromisoformat(data["created_at"])
                if created.tzinfo is not None:
                    created = created.replace(tzinfo=None)
                if now - created > ttl:
                    self.cleanup_session(child.name)
                    removed += 1
            except Exception:
                log.debug("skip cleanup for %s", child, exc_info=True)
        return removed
