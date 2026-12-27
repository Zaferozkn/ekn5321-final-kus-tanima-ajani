"""
Kullanici tarafindan tanimlanan klasoru izleme ve en son yuklenen
kus fotografini otomatik olarak secme modulu.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path
from typing import List, Optional


SUPPORTED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}


@dataclass
class PhotoCandidate:
    path: str
    filename: str
    modified_timestamp: float
    modified_iso: str
    size_kb: float

    def to_dict(self) -> dict:
        return asdict(self)


def load_saved_watch_folder(config_path: Path, default_folder: Path) -> Path:
    if config_path.exists():
        try:
            data = json.loads(config_path.read_text(encoding="utf-8"))
            saved = data.get("watch_folder", "").strip()
            if saved:
                return Path(saved)
        except Exception:
            pass
    default_folder.mkdir(parents=True, exist_ok=True)
    return default_folder


def save_watch_folder(config_path: Path, folder: Path) -> None:
    config_path.parent.mkdir(parents=True, exist_ok=True)
    data = {}
    if config_path.exists():
        try:
            data = json.loads(config_path.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    data["watch_folder"] = str(folder)
    config_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def list_folder_photos(folder: Path) -> List[PhotoCandidate]:
    """Klasordeki desteklenen fotograflari en yeni yuklenenden eskiye siralar."""
    if not folder.exists() or not folder.is_dir():
        return []

    items: List[PhotoCandidate] = []
    for p in folder.iterdir():
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS:
            st = p.stat()
            items.append(
                PhotoCandidate(
                    path=str(p),
                    filename=p.name,
                    modified_timestamp=st.st_mtime,
                    modified_iso=datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                    size_kb=round(st.st_size / 1024.0, 1),
                )
            )
    items.sort(key=lambda x: x.modified_timestamp, reverse=True)
    return items


def get_latest_photo(folder: Path) -> Optional[PhotoCandidate]:
    """Tanimli klasore en son yuklenen fotografi dondurur."""
    photos = list_folder_photos(folder)
    return photos[0] if photos else None
