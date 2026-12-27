"""
SQLite Tabanli Ajan Hafizasi ve Insan Geri Bildirim Modulu (AgentMemory).
- Her analiz edilen fotografi SHA-256 parmak iziyle kaydeder (ayni fotograf tekrar mi islendi?).
- Taninan turleri, reddedilen fotograflari, uretilen icerikleri ve 2. Ajan puanlarini saklar.
- Insan geri bildirimini (yanlis tur tahmini duzeltmesi) kaydeder ve sonraki analizlerde referans alir.
"""

from __future__ import annotations

import hashlib
import io
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional
from PIL import Image


def compute_image_hash(image: Image.Image) -> str:
    """Goruntunun deterministik SHA-256 ozetini (ilk 16 karakter) hesaplar."""
    buf = io.BytesIO()
    image.convert("RGB").save(buf, format="PNG")
    return hashlib.sha256(buf.getvalue()).hexdigest()[:16]


class AgentMemory:
    """Yerel SQLite veritabani ile ajan hafizasi ve insan duzeltmelerini yonetir."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS analysis_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    image_hash TEXT NOT NULL,
                    filename TEXT,
                    status TEXT NOT NULL,
                    predicted_scientific TEXT,
                    predicted_turkish TEXT,
                    confidence REAL,
                    cosine_similarity REAL,
                    blur_score REAL,
                    reviewer_score INTEGER,
                    reviewer_approved INTEGER,
                    reviewer_rounds INTEGER,
                    title_tr TEXT,
                    caption_tr TEXT,
                    reason TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS human_feedback (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    updated_at TEXT NOT NULL,
                    image_hash TEXT NOT NULL UNIQUE,
                    original_scientific TEXT,
                    corrected_scientific TEXT NOT NULL,
                    corrected_turkish TEXT NOT NULL,
                    note TEXT
                )
                """
            )

    def find_previous_run(self, image_hash: str) -> Optional[Dict]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM analysis_history
                WHERE image_hash = ?
                ORDER BY id DESC LIMIT 1
                """,
                (image_hash,),
            ).fetchone()
            return dict(row) if row else None

    def get_human_correction(self, image_hash: str) -> Optional[Dict]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM human_feedback WHERE image_hash = ?",
                (image_hash,),
            ).fetchone()
            return dict(row) if row else None

    def save_human_correction(
        self,
        image_hash: str,
        original_scientific: str,
        corrected_scientific: str,
        corrected_turkish: str,
        note: str = "",
    ) -> None:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO human_feedback (
                    updated_at, image_hash, original_scientific,
                    corrected_scientific, corrected_turkish, note
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(image_hash) DO UPDATE SET
                    updated_at = excluded.updated_at,
                    corrected_scientific = excluded.corrected_scientific,
                    corrected_turkish = excluded.corrected_turkish,
                    note = excluded.note
                """,
                (now, image_hash, original_scientific, corrected_scientific, corrected_turkish, note),
            )

    def record_run(
        self,
        image_hash: str,
        filename: str,
        status: str,
        predicted_scientific: str = "",
        predicted_turkish: str = "",
        confidence: float = 0.0,
        cosine_similarity: float = 0.0,
        blur_score: float = 0.0,
        reviewer_score: int = 0,
        reviewer_approved: bool = False,
        reviewer_rounds: int = 0,
        title_tr: str = "",
        caption_tr: str = "",
        reason: str = "",
    ) -> int:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO analysis_history (
                    created_at, image_hash, filename, status,
                    predicted_scientific, predicted_turkish, confidence,
                    cosine_similarity, blur_score, reviewer_score,
                    reviewer_approved, reviewer_rounds, title_tr, caption_tr, reason
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now,
                    image_hash,
                    filename,
                    status,
                    predicted_scientific,
                    predicted_turkish,
                    confidence,
                    cosine_similarity,
                    blur_score,
                    reviewer_score,
                    1 if reviewer_approved else 0,
                    reviewer_rounds,
                    title_tr,
                    caption_tr,
                    reason,
                ),
            )
            return int(cur.lastrowid)

    def list_recent_history(self, limit: int = 25) -> List[Dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM analysis_history ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def list_human_corrections(self, limit: int = 25) -> List[Dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM human_feedback ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_summary_stats(self) -> Dict[str, int]:
        with self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) FROM analysis_history").fetchone()[0]
            approved = conn.execute(
                "SELECT COUNT(*) FROM analysis_history WHERE status = 'AWAITING_USER_APPROVAL'"
            ).fetchone()[0]
            rejected = conn.execute(
                "SELECT COUNT(*) FROM analysis_history WHERE status != 'AWAITING_USER_APPROVAL'"
            ).fetchone()[0]
            corrections = conn.execute("SELECT COUNT(*) FROM human_feedback").fetchone()[0]
            return {
                "total_runs": int(total),
                "approved_runs": int(approved),
                "rejected_or_stopped": int(rejected),
                "human_corrections": int(corrections),
            }
