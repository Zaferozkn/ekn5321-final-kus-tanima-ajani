"""
Instagram Onay ve Yayinlama Modulu (InstagramPublisher).
Kullanici onayindan sonra:
  1) Resmi Meta Instagram Graph API bilgileri (IG_USER_ID, IG_ACCESS_TOKEN) ve
     kamusal HTTPS gorsel URL'si saglandiysa gercek Graph API yayinlama akisini
     (POST /{ig-user-id}/media -> POST /{ig-user-id}/media_publish) calistirir.
  2) Resmi API bilgileri saglanmadiysa ASLA paylasilmis gibi sahte basari gostermez;
     onaylanan gonderiyi Instagram formatinda (JPEG + metin + JSON) yerel
     'onaylanan_paylasimlar/' klasorune kaydeder ve durumu durustce raporlar.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path
from typing import Optional

import requests
from PIL import Image

from .content import GeneratedContent
from .research import ResearchReport
from .instagram_prep import prepare_instagram_jpeg, build_instagram_text


GRAPH_API_VERSION = "v21.0"


@dataclass
class PublishResult:
    success: bool
    mode: str  # "INSTAGRAM_GRAPH_API" | "LOCAL_APPROVED_PACKAGE" | "API_ERROR"
    message: str
    media_id: Optional[str] = None
    saved_folder: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)


class InstagramPublisher:
    def __init__(self, approved_dir: Path) -> None:
        self.approved_dir = Path(approved_dir)
        self.approved_dir.mkdir(parents=True, exist_ok=True)

    def save_approved_package(
        self,
        image: Image.Image,
        content: GeneratedContent,
        research: ResearchReport,
        full_report: dict,
    ) -> Path:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        slug = research.canonical_name.lower().replace(" ", "_")
        out_dir = self.approved_dir / f"{stamp}_{slug}"
        out_dir.mkdir(parents=True, exist_ok=True)

        (out_dir / "instagram_gorsel.jpg").write_bytes(prepare_instagram_jpeg(image))
        (out_dir / "instagram_metin.txt").write_text(
            build_instagram_text(content, research), encoding="utf-8"
        )
        (out_dir / "ajan_raporu.json").write_text(
            json.dumps(full_report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return out_dir

    def publish_after_approval(
        self,
        image: Image.Image,
        content: GeneratedContent,
        research: ResearchReport,
        full_report: dict,
        ig_user_id: str = "",
        ig_access_token: str = "",
        public_image_url: str = "",
    ) -> PublishResult:
        # Her durumda onaylanan paketi yerel arsiv klasorune kaydet
        saved_dir = self.save_approved_package(image, content, research, full_report)

        user_id = (ig_user_id or os.getenv("IG_USER_ID", "")).strip()
        token = (ig_access_token or os.getenv("IG_ACCESS_TOKEN", "")).strip()
        img_url = (public_image_url or os.getenv("IG_PUBLIC_IMAGE_URL", "")).strip()

        if not (user_id and token and img_url.startswith("https://")):
            return PublishResult(
                success=False,
                mode="LOCAL_APPROVED_PACKAGE",
                message=(
                    "Onayınız kaydedildi. Ancak resmî Meta Instagram Graph API için "
                    "IG_USER_ID, IG_ACCESS_TOKEN ve herkese açık HTTPS görsel URL'si "
                    "girilmediğinden canlı Instagram paylaşımı yapılmadı (gerçek paylaşım "
                    "yapılmış gibi gösterilmez). Paylaşıma hazır JPEG ve metin paketi yerel "
                    f"klasöre kaydedildi: {saved_dir.name}"
                ),
                saved_folder=str(saved_dir),
            )

        caption = build_instagram_text(content, research)[:2200]
        base = f"https://graph.facebook.com/{GRAPH_API_VERSION}/{user_id}"

        try:
            # 1. Asama: Media Container olustur
            c_resp = requests.post(
                f"{base}/media",
                data={
                    "image_url": img_url,
                    "caption": caption,
                    "access_token": token,
                },
                timeout=30,
            )
            c_resp.raise_for_status()
            creation_id = c_resp.json().get("id")
            if not creation_id:
                return PublishResult(
                    success=False,
                    mode="API_ERROR",
                    message=f"Meta Graph API media container ID döndürmedi: {c_resp.text}",
                    saved_folder=str(saved_dir),
                )

            # 2. Asama: Container'i yayinla
            p_resp = requests.post(
                f"{base}/media_publish",
                data={
                    "creation_id": creation_id,
                    "access_token": token,
                },
                timeout=30,
            )
            p_resp.raise_for_status()
            media_id = p_resp.json().get("id")
            if not media_id:
                return PublishResult(
                    success=False,
                    mode="API_ERROR",
                    message=f"Meta Graph API yayın kimliği (media_id) döndürmedi: {p_resp.text}",
                    saved_folder=str(saved_dir),
                )
            return PublishResult(
                success=True,
                mode="INSTAGRAM_GRAPH_API",
                message=f"Gönderi onayınızla Instagram'da başarıyla yayınlandı! (Media ID: {media_id})",
                media_id=media_id,
                saved_folder=str(saved_dir),
            )
        except Exception as exc:
            return PublishResult(
                success=False,
                mode="API_ERROR",
                message=(
                    f"Instagram Graph API paylaşım hatası: {exc}. "
                    f"Paylaşıma hazır paket yerel klasöre kaydedildi: {saved_dir.name}"
                ),
                saved_folder=str(saved_dir),
            )
