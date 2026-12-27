"""
Instagram paylasima hazir paket uretici.
Meta Instagram Graph API (2026) kosullari geregi otomatik yayinlama icin
Isletme/Icerik Uretici hesabi + Meta Uygulama Onayi + herkese acik HTTPS
gorsel sunucusu zorunludur. Bu sartlar saglanmadan gercek paylasim yapilmis
gibi gosterilmez; bunun yerine Instagram oranina (4:5 - 1.91:1, JPEG) uygun
gorsel ve metin paketi uretilir.
"""

from __future__ import annotations

import io
import json
import zipfile
from PIL import Image

from .content import GeneratedContent
from .research import ResearchReport


def prepare_instagram_jpeg(image: Image.Image, max_side: int = 1080) -> bytes:
    """Goruntuyu Instagram 4:5 - 1.91:1 en-boy orani ve JPEG formatina getirir."""
    rgb = image.convert("RGB")
    w, h = rgb.size
    ratio = w / max(h, 1)

    # Instagram sinirlari: min 0.8 (4:5), max 1.91
    if ratio < 0.8:
        new_h = int(w / 0.8)
        top = (h - new_h) // 2
        rgb = rgb.crop((0, top, w, top + new_h))
    elif ratio > 1.91:
        new_w = int(h * 1.91)
        left = (w - new_w) // 2
        rgb = rgb.crop((left, 0, left + new_w, h))

    rgb.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    rgb.save(buf, format="JPEG", quality=92, optimize=True)
    return buf.getvalue()


def build_instagram_text(content: GeneratedContent, research: ResearchReport) -> str:
    tags_line = " ".join(content.hashtags)
    return f"{content.title_tr}\n\n{content.caption_tr}\n\n{tags_line}\n"


def create_ready_to_post_zip(
    image: Image.Image,
    content: GeneratedContent,
    research: ResearchReport,
    full_report_dict: dict,
) -> bytes:
    """Paylasima hazir JPEG + metin + JSON raporunu tek ZIP byte dizisi olarak dondurur."""
    jpeg_bytes = prepare_instagram_jpeg(image)
    caption_txt = build_instagram_text(content, research)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("instagram_gorsel.jpg", jpeg_bytes)
        zf.writestr("instagram_metin.txt", caption_txt.encode("utf-8"))
        zf.writestr(
            "ajan_analiz_raporu.json",
            json.dumps(full_report_dict, ensure_ascii=False, indent=2).encode("utf-8"),
        )
    return buf.getvalue()
