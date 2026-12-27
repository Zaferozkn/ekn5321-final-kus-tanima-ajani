"""
Dogrulama ve Karar Mekanizmasi Modulu (DecisionEngine).
Gorsel tanima sonuclarini, GBIF taksonomik gecerliligini ve Turkiye gozlem
verilerini birlikte degerlendirir. Sonsuz donguyu onlemek icin en fazla 3 aday
degerlendirir (MAX_EVAL_ROUNDS = 3).
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import List, Optional

from .vision import VisionResult, CandidatePrediction
from .research import SpeciesResearcher, ResearchReport


MAX_EVAL_ROUNDS = 3


@dataclass
class DecisionOutcome:
    status: str  # VERIFIED | UNCERTAIN_STOP | REJECTED_NON_BIRD | OFFLINE_STOP | API_ERROR_STOP
    reason: str
    rounds_evaluated: int
    selected_candidate: Optional[CandidatePrediction] = None
    research: Optional[ResearchReport] = None
    evaluated_log: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        data = asdict(self)
        if self.selected_candidate:
            data["selected_candidate"] = self.selected_candidate.to_dict()
        if self.research:
            data["research"] = self.research.to_dict()
        return data


class DecisionEngine:
    """Ajanin otonom dogrulama ve karar mekanizmasi."""

    def __init__(
        self,
        min_prob: float = 0.45,
        min_cosine: float = 0.27,
        min_margin: float = 0.12,
        max_rounds: int = MAX_EVAL_ROUNDS,
    ) -> None:
        self.min_prob = min_prob
        self.min_cosine = min_cosine
        self.min_margin = min_margin
        self.max_rounds = max_rounds

    def evaluate(
        self,
        vision: VisionResult,
        researcher: SpeciesResearcher,
        simulate_offline: bool = False,
        simulate_api_error: bool = False,
    ) -> DecisionOutcome:
        log: List[str] = []
        warnings: List[str] = []

        if not vision.is_bird:
            log.append(
                f"Adim 1 Red: Taksonomi kapisi '{vision.gate_label}' dondurdu (Aves={vision.aves_probability:.3f})."
            )
            return DecisionOutcome(
                status="REJECTED_NON_BIRD",
                reason=(
                    "Fotografta net bir kus tespit edilemedi "
                    f"(Taksonomi kapisi: {vision.gate_label}, kus olasiligi: {vision.aves_probability:.2f}). "
                    "Fotografta kus yoksa veya kus cok uzaktaysa yakinlastirip kirparak tekrar deneyin."
                ),
                rounds_evaluated=0,
                evaluated_log=log,
            )

        if vision.is_blurry:
            log.append(
                f"Adim 1b Red: Fotograf yayin kalitesi icin fazla bulanik (netlik skoru={vision.blur_score})."
            )
            return DecisionOutcome(
                status="REJECTED_BLURRY",
                reason=(
                    f"Fotograf netlik esiginin altinda kaldi (netlik skoru={vision.blur_score}). "
                    "Bulanik fotografin yanlis taninmamasi ve dusuk kalitede yayinlanmamasi icin islem durduruldu."
                ),
                rounds_evaluated=0,
                evaluated_log=log,
                warnings=[f"Bulanik fotograf engellendi (netlik={vision.blur_score})."],
            )

        if not vision.top_candidates:
            return DecisionOutcome(
                status="UNCERTAIN_STOP",
                reason="Gorsel tanima modulu hicbir aday tur uretemedi.",
                rounds_evaluated=0,
                evaluated_log=log,
            )

        candidates_to_check = vision.top_candidates[: self.max_rounds]
        rounds = 0

        for idx, cand in enumerate(candidates_to_check, start=1):
            rounds = idx
            log.append(
                f"Tur {idx}: Aday '{cand.scientific_name}' (p={cand.probability:.3f}, cos={cand.cosine_similarity:.3f}) arastiriliyor."
            )

            if idx == 1 and cand.cosine_similarity < self.min_cosine:
                log.append(
                    f"Tur {idx} Durduruldu: En iyi adayın kosinus benzerligi ({cand.cosine_similarity:.3f}) "
                    f"esik degerin ({self.min_cosine}) altinda. Tur Turkiye listesi disinda olabilir."
                )
                return DecisionOutcome(
                    status="UNCERTAIN_STOP",
                    reason=(
                        "Gorsel benzerlik skoru guvenli esigin altinda kaldi "
                        f"(kosinus={cand.cosine_similarity:.3f} < {self.min_cosine}). "
                        "Kus Turkiye listesi disinda bir tur olabilir veya goruntu yetersiz."
                    ),
                    rounds_evaluated=rounds,
                    selected_candidate=cand,
                    evaluated_log=log,
                    warnings=warnings,
                )

            research = researcher.research_species(
                cand.scientific_name,
                fallback_english_name=cand.english_name,
                simulate_offline=simulate_offline,
                simulate_api_error=simulate_api_error,
            )

            if research.offline_mode:
                log.append("Tur 1 Durduruldu: Internet baglantisi olmadigi icin dis kaynak dogrulamasi yapilamadi.")
                return DecisionOutcome(
                    status="OFFLINE_STOP",
                    reason=(
                        "Internet baglantisi kesik oldugu icin GBIF ve Wikipedia dogrulamasi yapilamadi. "
                        "Halusinasyonu onlemek adina kaynaksiz icerik uretilmedi."
                    ),
                    rounds_evaluated=rounds,
                    selected_candidate=cand,
                    research=research,
                    evaluated_log=log,
                    warnings=warnings,
                )

            if not research.gbif_valid and research.api_errors:
                log.append(f"Tur {idx} API Hatasi: {'; '.join(research.api_errors)}")
                return DecisionOutcome(
                    status="API_ERROR_STOP",
                    reason=(
                        "Harici kaynak API'lerinden yanit alinamadi. "
                        "Dogrulanmamis bilgiyle paylasim olusturulmamasi icin islem durduruldu."
                    ),
                    rounds_evaluated=rounds,
                    selected_candidate=cand,
                    research=research,
                    evaluated_log=log,
                    warnings=warnings,
                )

            if not research.gbif_valid:
                log.append(f"Tur {idx} Red: '{cand.scientific_name}' GBIF omurgasinda gecerli tur olarak bulunamadi.")
                continue

            if getattr(research, "gbif_tr_occ_error", False):
                warnings.append(
                    "GBIF Turkiye gozlem servisine gecici olarak ulasilamadi (0 kayit olarak yorumlanmadi)."
                )
            elif research.gbif_tr_occurrences == 0:
                warnings.append(
                    f"'{cand.scientific_name}' gecerli bir tur ancak GBIF'te Turkiye kaydi 0; bolgesel tutarlilik zayif."
                )

            has_text_source = bool(research.wiki_tr_summary or research.wiki_en_summary)
            if idx == 1 and cand.probability >= self.min_prob and has_text_source:
                if vision.margin_top1_top2 < self.min_margin:
                    warnings.append(
                        f"Ilk iki aday birbirine yakin (fark={vision.margin_top1_top2:.2f}); alternatif turleri inceleyin."
                    )
                log.append(
                    f"Tur {idx} Onaylandi: GBIF={research.gbif_match_type}/{research.gbif_status}, "
                    f"TR kayit={research.gbif_tr_occurrences}, kaynak sayisi={len(research.sources)}."
                )
                return DecisionOutcome(
                    status="VERIFIED",
                    reason="Gorsel tanima, GBIF taksonomi dogrulamasi ve kaynak arastirmasi tutarli.",
                    rounds_evaluated=rounds,
                    selected_candidate=cand,
                    research=research,
                    evaluated_log=log,
                    warnings=warnings,
                )

            log.append(
                f"Tur {idx} Yetersiz Guven: p={cand.probability:.3f} (esik={self.min_prob}), kaynak={has_text_source}."
            )

        return DecisionOutcome(
            status="UNCERTAIN_STOP",
            reason=(
                f"En fazla {self.max_rounds} aday degerlendirildi ancak hicbiri guvenli esigi "
                f"(p>={self.min_prob}, cos>={self.min_cosine}) gecemedi. Yanlis bilgi uretmemek icin islem durduruldu."
            ),
            rounds_evaluated=rounds,
            selected_candidate=vision.top_candidates[0],
            evaluated_log=log,
            warnings=warnings,
        )
