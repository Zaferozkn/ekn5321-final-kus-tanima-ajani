"""
2. Ajan: Bagimsiz Denetim ve Kalite Kontrol Ajani (ReviewerAgent).
1. Ajan'in (Uretici Ajan) olusturdugu icerigi;
  - Bilimsel ad korunumu,
  - Kaynak disi uydurma / yer tutucu kontrolu,
  - Turkce ve Ingilizce tutarlilik,
  - Instagram 2200 karakter ve hashtag sinirlari,
  - Gorsel/GBIF tutarliligi
acisindan bagimsiz olarak denetler.
Onaylamazsa somut duzeltme yonergesi uretir ve 1. Ajan'a geri gonderir.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional

import requests

from .research import ResearchReport
from .content import evaluate_content, EditorEvaluation


@dataclass
class ReviewDecision:
    approved: bool
    total_score: int
    criteria_scores: Dict[str, int]
    feedback: List[str]
    reviewer_engine: str  # "rule_based_auditor" | "rule_based+ollama:gemma4:e4b"
    llm_comment: str = ""
    revision_round: int = 1

    def to_dict(self) -> dict:
        return asdict(self)


class ReviewerAgent:
    """
    Ikinci Ajan (Denetleyici): 1. Ajan'in ciktisini bagimsiz rubrik ve
    istege bagli yerel LLM denetimiyle kontrol eder.
    """

    def __init__(
        self,
        min_score: int = 85,
        ollama_url: str = "http://localhost:11434/api/generate",
        ollama_model: str = "gemma4:e4b",
    ) -> None:
        self.min_score = min_score
        self.ollama_url = ollama_url
        self.ollama_model = ollama_model

    def _optional_llm_audit(
        self,
        title_tr: str,
        caption_tr: str,
        caption_en: str,
        research: ResearchReport,
        timeout: int = 25,
    ) -> Optional[dict]:
        prompt = (
            "Sen bagimsiz bir bilimsel icerik denetleyici ajansin (2. Ajan).\n"
            "Asagidaki Instagram taslagini YALNIZCA verilen dogrulanmis kaynaklarla karsilastir.\n"
            "Kaynakta olmayan uydurma bir bilgi veya bilimsel isim hatasi var mi?\n"
            'JSON dondur: {"consistent": true/false, "comment": "kisa Turkce degerlendirme"}\n\n'
            f"BILIMSEL AD: {research.canonical_name} ({research.turkish_name} / {research.english_name})\n"
            f"KAYNAK TR: {research.wiki_tr_summary[:450]}\n"
            f"KAYNAK EN: {research.wiki_en_summary[:450]}\n\n"
            f"TASLAK BASLIK: {title_tr}\n"
            f"TASLAK TR: {caption_tr}\n"
            f"TASLAK EN: {caption_en}\n"
        )
        payload = {
            "model": self.ollama_model,
            "prompt": prompt,
            "stream": False,
            "think": False,
            "keep_alive": "2m",
            "format": "json",
            "options": {"num_ctx": 1536, "num_predict": 120, "temperature": 0.1},
        }
        try:
            resp = requests.post(self.ollama_url, json=payload, timeout=timeout)
            resp.raise_for_status()
            return json.loads(resp.json().get("response", "{}"))
        except Exception:
            return None

    def review(
        self,
        title_tr: str,
        caption_tr: str,
        caption_en: str,
        hashtags: List[str],
        research: ResearchReport,
        revision_round: int,
        use_ollama_reviewer: bool = False,
    ) -> ReviewDecision:
        # 1. Deterministik seffaf kural denetimi (100 puan)
        base_eval: EditorEvaluation = evaluate_content(
            title_tr=title_tr,
            caption_tr=caption_tr,
            caption_en=caption_en,
            hashtags=hashtags,
            research=research,
            revision_round=revision_round,
            min_score=self.min_score,
        )
        feedback = list(base_eval.feedback)
        score = base_eval.total_score
        approved = base_eval.passed
        reviewer_engine = "rule_based_auditor"
        llm_comment = ""

        # 2. Ek bagimsiz kaynak-sayi tutarlilik kontrolu (uydurma cm/kg/yil uyarisi)
        combined_draft = f"{title_tr} {caption_tr} {caption_en}"
        papers_corpus = " ".join(
            f"{p.get('title', '')} {p.get('journal', '')} {p.get('year', '')} {p.get('abstract', '')}"
            for p in getattr(research, "scientific_papers", [])
        )
        gbif_desc_corpus = " ".join(getattr(research, "gbif_descriptions", []))
        source_corpus = " ".join(
            [
                research.wiki_tr_full,
                research.wiki_tr_summary,
                research.wiki_en_full,
                research.wiki_en_summary,
                gbif_desc_corpus,
                papers_corpus,
                str(research.gbif_tr_occurrences),
            ]
        )
        draft_measures = re.findall(r"\b\d+\s*(?:cm|mm|kg|gram|g|km)\b", combined_draft.lower())
        for m in draft_measures:
            num = re.findall(r"\d+", m)[0]
            if num not in source_corpus:
                feedback.append(f"Kaynaklarda bulunmayan olcu tespit edildi: '{m}'.")
                score = max(0, score - 15)
                approved = False

        # 3. Istege bagli ikinci ajan yerel LLM denetimi
        if use_ollama_reviewer and approved:
            audit = self._optional_llm_audit(title_tr, caption_tr, caption_en, research)
            if audit is not None:
                reviewer_engine = f"rule_based+ollama:{self.ollama_model}"
                llm_comment = str(audit.get("comment", "")).strip()
                if audit.get("consistent") is False:
                    approved = False
                    score = max(0, score - 20)
                    feedback.append(f"2. Ajan (LLM Denetci) tutarsizlik bildirdi: {llm_comment}")

        # 2b. Bilimsel kaynak dogrulama kontrolu (en az 2 dogrulanmis kaynak olmali)
        if len(research.sources) < 2:
            feedback.append("Yeterli bilimsel kaynak dogrulamasi bulunamadi (en az 2 kaynak gerekli).")
            score = max(0, score - 15)
            approved = False

        # 2c. Klise giris kalibi denetimi
        low_cap = caption_tr.strip().lower()
        if any(low_cap.startswith(b) for b in ("bugünkü karede", "karşınızda", "bugünün sürpriz")):
            feedback.append("Metin kalip ifadeyle basliyor; dogrudan kusun adiyla baslamali.")
            score = max(0, score - 10)
            approved = False

        return ReviewDecision(
            approved=approved and score >= self.min_score,
            total_score=score,
            criteria_scores=base_eval.criteria_scores,
            feedback=feedback,
            reviewer_engine=reviewer_engine,
            llm_comment=llm_comment,
            revision_round=revision_round,
        )
