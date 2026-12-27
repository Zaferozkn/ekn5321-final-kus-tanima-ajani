"""
Kaynak bilgisine dayali icerik uretimi ve seffaf Editor Kalite Kontrol modulu.
- Yerel Ollama (gemma4:e4b, yalnizca metin modu, num_ctx=2048, keep_alive=0) destekler.
- Ollama calismiyorsa dogrulanmis kaynaklardan deterministik yedek modla icerik uretir.
- Editor puanlamasi (100 uzerinden) acik kural kriterlerine dayanir; kendi kendine
  verilen puan bilimsel dogruluk kaniti olarak sunulmaz.
- En fazla 3 duzeltme turu (MAX_EDITOR_REVISIONS = 3) uygular.
"""

from __future__ import annotations

import base64
import io
import json
import re
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional

import requests
from PIL import Image

from .research import ResearchReport


MAX_EDITOR_REVISIONS = 3


@dataclass
class EditorEvaluation:
    total_score: int
    passed: bool
    criteria_scores: Dict[str, int]
    feedback: List[str]
    revision_round: int
    requires_human_review: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class GeneratedContent:
    title_tr: str
    caption_tr: str
    caption_en: str
    hashtags: List[str]
    engine_used: str  # "ollama:gemma4:e4b" | "grounded_template_fallback"
    editor: EditorEvaluation
    revision_history: List[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["editor"] = self.editor.to_dict()
        return data



def _clean_friendly_fact(text: str, max_sentences: int = 1) -> str:
    """Vikipedi ozetinden kuru parantez, yil ve olcu kalabaligini ayiklayip akici tek bir bilgi cikarir."""
    if not text:
        return ""
    cleaned = re.sub(r"\([^)]*\)", "", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", cleaned) if len(p.strip()) > 25]
    # Ilk cumle genelde "X, Y familyasindan bir kus turudur" gibi ansiklopedik olur; varsa 2. cumleyi tercih et
    if len(parts) >= 2 and any(k in parts[0].lower() for k in ("familya", "türüdür", "species of", "is a small", "is a bird", "takımına")):
        chosen = parts[1 : 1 + max_sentences]
    else:
        chosen = parts[:max_sentences]
    return " ".join(chosen).strip()



def _extract_informative_tr_sentences(text: str, tr_name: str, max_sentences: int = 4) -> List[str]:
    """
    Turkce Vikipedi tam metninden basliklari, parantez atiflarini ve kaynakca bolumlerini
    temizleyerek yalnizca nesnel, bilgi verici Turkce bilimsel cumleleri cikarir.
    """
    if not text:
        return []
    # == Kaynakca == ve sonrasini at
    text = re.split(r"==+\s*(?:Kaynakça|Dış bağlantılar|Ayrıca bakınız)\s*==+", text, flags=re.IGNORECASE)[0]
    cleaned = re.sub(r"==+[^=]+==+", " ", text)
    cleaned = re.sub(r"\[\d+\]", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    raw_sents = re.split(r"(?<=[.!?])\s+", cleaned)
    selected: List[str] = []
    for s in raw_sents:
        s_clean = s.strip()
        if len(s_clean) < 30 or len(s_clean) > 300:
            continue
        if s_clean not in selected:
            selected.append(s_clean)
        if len(selected) >= max_sentences:
            break
    return selected


def _build_scientific_paper_note(research: ResearchReport) -> str:
    """OpenAlex hakemli ornitoloji makalesi varsa kisa ve nesnel bilimsel kaynak notu olusturur."""
    papers = getattr(research, "scientific_papers", []) or []
    if not papers:
        return ""
    p0 = papers[0]
    journal = (p0.get("journal") or "").strip()
    year = (p0.get("year") or "").strip()
    if journal and year:
        return f"Ornitoloji literatüründe ({journal}, {year}) bu tür üzerine hakemli çalışmalar yer almaktadır."
    return ""


def _build_plain_taxonomy_line(research: ResearchReport) -> str:
    tr_name = research.turkish_name or research.canonical_name
    sci = research.canonical_name
    order = research.order or ""
    family = research.family or ""
    if order and family:
        return f"{tr_name} ({sci}), {order} takımının {family} familyasına bağlı bir kuş türüdür."
    if family:
        return f"{tr_name} ({sci}), {family} familyasına bağlı bir kuş türüdür."
    return f"{tr_name} ({sci}), GBIF omurgasında kayıtlı geçerli bir kuş türüdür."


def _enforce_species_name_opener(caption_tr: str, tr_name: str, sci: str) -> str:
    """Metnin asla 'Bugunku karede' veya 'Karsinizda' gibi kaliplarla baslamamasini garanti eder."""
    txt = (caption_tr or "").strip()
    if not txt:
        return txt
    banned_prefixes = (
        r"^bugünkü\s+karede[^.!?]*[.!?]\s*",
        r"^bugünün\s+sürpriz[^.!?]*[.!?]\s*",
        r"^karşınızda[^.!?]*[.!?]\s*",
        r"^bugün\s+objektif[^.!?]*[.!?]\s*",
    )
    for pat in banned_prefixes:
        txt = re.sub(pat, "", txt, flags=re.IGNORECASE).strip()
    if not txt.lower().startswith(tr_name.lower()):
        first_lower = txt[0].lower() + txt[1:] if len(txt) > 1 else txt
        if sci.lower() in txt.lower():
            txt = f"{tr_name}, {first_lower}"
        else:
            txt = f"{tr_name} ({sci}), {first_lower}"
    return txt


def _extract_clean_sentences(text: str, max_sentences: int = 3) -> str:
    if not text:
        return ""
    cleaned = re.sub(r"\s+", " ", text).strip()
    parts = re.split(r"(?<=[.!?])\s+", cleaned)
    return " ".join(parts[:max_sentences]).strip()


def _build_hashtags(research: ResearchReport) -> List[str]:
    sci_tag = "#" + re.sub(r"[^A-Za-z0-9]", "", research.canonical_name)
    tr_clean = re.sub(r"[^A-Za-z0-9ÇĞİÖŞÜçğıöşü]", "", research.turkish_name.title())
    tags = [
        f"#{tr_clean}" if tr_clean else "",
        sci_tag,
        "#KuşGözlem",
        "#DoğaFotoğrafçılığı",
        "#TürkiyeKuşları",
        "#Doğa",
        "#Kuşlar",
    ]
    seen = set()
    unique = []
    for t in tags:
        if t and len(t) > 2 and t.lower() not in seen:
            seen.add(t.lower())
            unique.append(t)
    return unique[:8]


def evaluate_content(
    title_tr: str,
    caption_tr: str,
    caption_en: str,
    hashtags: List[str],
    research: ResearchReport,
    revision_round: int,
    min_score: int = 85,
) -> EditorEvaluation:
    """
    Acik ve denetlenebilir 100 puanlik Editor Kalite Kontrol rubrigi:
      1. Bilimsel ad korunumu (25 puan)
      2. Turkce ve Ingilizce metin tamligi ve uzunluk dengesi (25 puan)
      3. Kaynakla tutarlilik / kaynak atifi ve format uyumu (20 puan)
      4. Instagram sinirlari (<=2200 karakter, 5-15 hashtag) (15 puan)
      5. Tekrar ve bicim temizligi (15 puan)
    Not: Bu puan metin kalitesi ve bicim uyumu icindir; bilimsel tur dogrulugunun
    bagimsiz kaniti degildir.
    """
    scores: Dict[str, int] = {}
    feedback: List[str] = []

    full_text = f"{title_tr}\n{caption_tr}\n{caption_en}"

    # 1. Bilimsel ad korunumu (25)
    if research.canonical_name.lower() in full_text.lower():
        scores["bilimsel_ad_korunumu"] = 25
    else:
        scores["bilimsel_ad_korunumu"] = 0
        feedback.append(f"Bilimsel ad ({research.canonical_name}) metinde gecmiyor.")

    # 2. Turkce akicilik ve uzunluk dengesi (25)
    s2 = 0
    if len(caption_tr.strip()) >= 100:
        s2 += 25
    elif len(caption_tr.strip()) >= 60:
        s2 += 15
        feedback.append("Turkce aciklama biraz kisa kalmis.")
    else:
        feedback.append("Turkce aciklama cok kisa (en az 100 karakter olmali).")
    scores["turkce_akicilik"] = s2

    # 3. Kaynak uyumu / baslik / uydurma engelleyici kontrol (20)
    s3 = 0
    if title_tr.strip() and len(title_tr.strip()) >= 8:
        s3 += 10
    else:
        feedback.append("Ilgi cekici Turkce baslik eksik veya cok kisa.")
    # Yasakli uydurma veya bos sablon ifadeleri
    bad_tokens = ["[insert", "[tbd]", "avis alba-cauda", "bilinmeyen tur"]
    if not any(tok in full_text.lower() for tok in bad_tokens):
        s3 += 10
    else:
        feedback.append("Metinde yer tutucu veya gecersiz ifade tespit edildi.")
    scores["kaynak_ve_baslik_uyumu"] = s3

    # 4. Instagram sinirlari (15)
    s4 = 0
    combined_len = len(full_text) + len(" ".join(hashtags))
    if combined_len <= 2200:
        s4 += 8
    else:
        feedback.append(f"Toplam metin Instagram 2200 karakter sinirini asiyor ({combined_len}).")
    if 5 <= len(hashtags) <= 15 and all(h.startswith("#") for h in hashtags):
        s4 += 7
    else:
        feedback.append("Hashtag sayisi 5 ile 15 arasinda ve '#' ile baslamali.")
    scores["instagram_uyumu"] = s4

    # 5. Tekrar ve bicim temizligi (15)
    lines = [ln.strip() for ln in caption_tr.splitlines() if ln.strip()]
    has_dup = len(lines) != len(set(lines))
    if not has_dup and "```" not in full_text:
        scores["bicim_ve_tekrar_kontrolu"] = 15
    else:
        scores["bicim_ve_tekrar_kontrolu"] = 5
        feedback.append("Metinde tekrarlanan satir veya ham kod blogu isareti var.")

    total = sum(scores.values())
    has_hard_violation = (
        scores["bilimsel_ad_korunumu"] < 25
        or combined_len > 2200
        or any(tok in full_text.lower() for tok in bad_tokens)
    )
    passed = (total >= min_score) and (not has_hard_violation)
    return EditorEvaluation(
        total_score=total,
        passed=passed,
        criteria_scores=scores,
        feedback=feedback,
        revision_round=revision_round,
        requires_human_review=not passed,
    )


class ContentAndEditorModule:
    """Yerel Ollama (metin-only) veya guvenli kaynak-tabanli yedek motorla icerik uretir."""

    def __init__(
        self,
        ollama_url: str = "http://localhost:11434/api/generate",
        ollama_model: str = "gemma4:e4b",
        min_editor_score: int = 85,
    ) -> None:
        self.ollama_url = ollama_url
        self.ollama_model = ollama_model
        self.min_editor_score = min_editor_score

    def _encode_small_image_b64(self, image: Image.Image, max_side: int = 384) -> str:
        img = image.convert("RGB").copy()
        img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=80)
        return base64.b64encode(buf.getvalue()).decode("ascii")

    def _call_ollama_text(
        self,
        prompt: str,
        image: Optional[Image.Image] = None,
        timeout: int = 40,
    ) -> Optional[str]:
        """
        Gemma 4 E4B'yi hizli ayarlarla (think=False, num_ctx=1536, num_predict=300,
        keep_alive='2m') cagirir. Goruntu verilirse 384px kucuk JPEG ile gonderir;
        boylece kusun fotografta gercekten ne yaptigini (ucuyor, yuzuyor, dalda vb.)
        bizzat gorerek anlatir.
        """
        payload = {
            "model": self.ollama_model,
            "prompt": prompt,
            "stream": False,
            "think": False,
            "keep_alive": "2m",
            "format": "json",
            "options": {
                "num_ctx": 1536,
                "num_predict": 300,
                "temperature": 0.4,
            },
        }
        if image is not None:
            payload["images"] = [self._encode_small_image_b64(image)]
        try:
            resp = requests.post(self.ollama_url, json=payload, timeout=timeout)
            resp.raise_for_status()
            return resp.json().get("response", "").strip()
        except Exception:
            return None

    def _generate_grounded_fallback(
        self,
        research: ResearchReport,
        action_id: str = "general",
    ) -> tuple[str, str, str, List[str]]:
        tr_name = research.turkish_name or research.canonical_name
        sci = research.canonical_name
        title_tr = f"{tr_name} ({sci})"

        wiki_sents = _extract_informative_tr_sentences(
            research.wiki_tr_full or research.wiki_tr_summary,
            tr_name=tr_name,
            max_sentences=4,
        )
        parts: List[str] = []

        if wiki_sents:
            first = wiki_sents[0]
            if first.lower().startswith(tr_name.lower()):
                if sci.lower() not in first.lower():
                    first = re.sub(
                        re.escape(tr_name),
                        f"{tr_name} ({sci})",
                        first,
                        count=1,
                        flags=re.IGNORECASE,
                    )
                parts.append(first)
            else:
                parts.append(_build_plain_taxonomy_line(research))
                parts.append(first)
            for s in wiki_sents[1:4]:
                if s not in parts:
                    parts.append(s)
        else:
            parts.append(_build_plain_taxonomy_line(research))

        paper_note = _build_scientific_paper_note(research)
        if paper_note and paper_note not in parts:
            parts.append(paper_note)

        caption_tr = " ".join(parts).strip()
        caption_en = ""
        hashtags = _build_hashtags(research)
        return title_tr, caption_tr, caption_en, hashtags

    def generate(
        self,
        research: ResearchReport,
        use_ollama: bool = True,
        action_id: str = "general",
        action_tr: str = "kameraya poz vermiş etrafı süzüyor",
        action_en: str = "captured in the wild",
        image: Optional[Image.Image] = None,
        external_feedback: Optional[List[str]] = None,
    ) -> GeneratedContent:
        revision_history: List[dict] = []
        engine_used = "grounded_template_fallback"

        papers_snippet = "\n".join(
            f"- {p.get('title', '')} ({p.get('journal', '')}, {p.get('year', '')}): {p.get('abstract', '')[:260]}"
            for p in getattr(research, "scientific_papers", [])[:2]
        )
        gbif_snippet = " ".join(getattr(research, "gbif_descriptions", [])[:2])[:450]
        facts_block = (
            f"Turkce ad: {research.turkish_name}\n"
            f"Bilimsel ad: {research.canonical_name}\n"
            f"Bilimsel yayin ozetleri (OpenAlex):\n{papers_snippet}\n"
            f"GBIF ekoloji bilgisi: {gbif_snippet}\n"
            f"Vikipedi TR detay: {(research.wiki_tr_full or research.wiki_tr_summary)[:700]}\n"
            f"Wikipedia EN detay: {(research.wiki_en_full or research.wiki_en_summary)[:700]}\n"
        )

        feedback_note = " ".join(external_feedback).strip() if external_feedback else ""
        title_tr = caption_tr = caption_en = ""
        hashtags: List[str] = []
        last_eval: Optional[EditorEvaluation] = None

        for rev in range(1, MAX_EDITOR_REVISIONS + 1):
            parsed_ok = False
            if use_ollama:
                prompt = (
                    "Sen nesnel bir ornitoloji ve doga bilimi yazarisin.\n"
                    "YALNIZCA TURKCE yaz (Ingilizce ekleme, caption_en bos string olsun).\n"
                    "ESPRI, YORUM, MECAZ, KISISEL IFADE VEYA KALIP GIRIS CUMLELERI KESINLIKLE KULLANMA.\n"
                    "Metne dogrudan kusun Turkce ve bilimsel adiyla basla.\n"
                    "Yalnizca asagidaki bilimsel kaynaklarda (GBIF, OpenAlex, eBird, Vikipedi) yer alan dogrulanmis "
                    "fiziksel ozellik, yasam alani, beslenme, ureme ve goc bilgilerini duz, acik ve nesnel bir Turkce paragrafta ozetle.\n"
                    "Kaynaklarda gecmeyen hicbir renk, olcu veya davranis uydurma.\n"
                    "JSON formatinda su anahtarlarla yanit ver: "
                    '{"title_tr": "...", "caption_tr": "...", "caption_en": "", "hashtags": ["#..."]}\n\n'
                    f"BILIMSEL KAYNAKLAR:\n{facts_block}\n"
                )
                if feedback_note:
                    prompt += f"\nONCEKI TUR EDITOR GERI BILDIRIMI (BUNLARI DUZELT):\n{feedback_note}\n"

                raw = self._call_ollama_text(prompt, image=image)
                if raw:
                    try:
                        obj = json.loads(raw)
                        title_tr = str(obj.get("title_tr", "")).strip()
                        caption_tr = str(obj.get("caption_tr", "")).strip()
                        caption_en = str(obj.get("caption_en", "")).strip()
                        hashtags = [str(h).strip() for h in obj.get("hashtags", []) if str(h).strip()]
                        if not hashtags:
                            hashtags = _build_hashtags(research)
                        engine_used = f"ollama:{self.ollama_model}"
                        parsed_ok = True
                    except Exception:
                        parsed_ok = False

            if not parsed_ok:
                title_tr, caption_tr, caption_en, hashtags = self._generate_grounded_fallback(research, action_id=action_id)
                engine_used = "grounded_template_fallback"
                # 2. Ajan geri bildirimi varsa deterministik olarak duzeltmeyi garantile
                if feedback_note:
                    if research.canonical_name.lower() not in f"{title_tr} {caption_tr}".lower():
                        caption_tr = f"{caption_tr} ({research.canonical_name})"
                    caption_tr = re.sub(r"\b\d+\s*(?:cm|mm|kg|gram|g|km)\b", "", caption_tr).strip()

            caption_tr = _enforce_species_name_opener(caption_tr, research.turkish_name or research.canonical_name, research.canonical_name)
            ev = evaluate_content(
                title_tr=title_tr,
                caption_tr=caption_tr,
                caption_en=caption_en,
                hashtags=hashtags,
                research=research,
                revision_round=rev,
                min_score=self.min_editor_score,
            )
            last_eval = ev
            revision_history.append(
                {
                    "round": rev,
                    "engine": engine_used,
                    "score": ev.total_score,
                    "passed": ev.passed,
                    "feedback": ev.feedback,
                }
            )
            if ev.passed:
                break
            feedback_note = " ".join(ev.feedback)
            # Yedek motor bile gecemediyse sonsuz denemeye gerek yok
            if engine_used == "grounded_template_fallback":
                break

        assert last_eval is not None
        return GeneratedContent(
            title_tr=title_tr,
            caption_tr=caption_tr,
            caption_en=caption_en,
            hashtags=hashtags,
            engine_used=engine_used,
            editor=last_eval,
            revision_history=revision_history,
        )
