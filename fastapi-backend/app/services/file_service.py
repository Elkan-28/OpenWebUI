import shutil
import uuid
from pathlib import Path
from typing import Optional, Tuple

from app.config import Settings, get_settings


class FileService:
    def __init__(self, settings: Optional[Settings] = None):
        self.settings = settings or get_settings()

    def ensure_upload_dir(self) -> Path:
        path = Path(self.settings.UPLOAD_DIR)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def save_upload(self, filename: str, data: bytes, content_type: Optional[str]) -> Tuple[str, Path]:
        upload_root = self.ensure_upload_dir()
        file_id = str(uuid.uuid4())
        safe_name = "".join(c for c in filename if c.isalnum() or c in "._- ")[:200] or "file"
        dest = upload_root / f"{file_id}_{safe_name}"
        dest.write_bytes(data)
        return file_id, dest

    def delete_path(self, path: Path) -> None:
        if path.is_file():
            path.unlink()
