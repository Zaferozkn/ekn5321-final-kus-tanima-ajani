"""
Iki Ajanli Orkestrator (BirdAgent):
  - SQLite Ajan Hafizasi (AgentMemory): Ayni fotografin daha once islenip islenmedigini
    ve insan duzeltmesi (human feedback) olup olmadigini kontrol eder.
  - 1. Ajan (Uretici Ajan): BioCLIP 1 gorsel tanima & netlik kapisi -> GBIF/Wikidata/Wikipedia
    dogrulamasi -> Karar mekanizmasi -> Akici Turkce Instagram icerigi uretimi.
  - 2. Ajan (Denetleyici Ajan / ReviewerAgent): 1. Ajan'in icerigini bagimsiz olarak
    denetler; reddederse somut geri bildirimini (external_feedback) 1. Ajan'a iletir (maks 3 tur).
  - Onaylanan icerik Instagram gonderi onizlemesiyle kullanici onayina sunulur;
    reddedilen iceriklerin paylasimi kilitlenir.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Callable, Dict, List, Optional
from PIL import Image

from .vision import BioCLIPRecognizer, VisionResult
from .research import SpeciesResearcher
from .decision import DecisionEngine, DecisionOutcome
from .content import ContentAndEditorModule, GeneratedContent, MAX_EDITOR_REVISIONS
from .reviewer_agent import ReviewerAgent, ReviewDecision
from .folder_watcher import get_latest_photo, PhotoCandidate
from .memory import AgentMemory, compute_image_hash


@dataclass
class AgentRunResult:
    status: str  # AWAITING_USER_APPROVAL | HUMAN_REVIEW_REQUIRED | REJECTED_BLURRY | UNCERTAIN_STOP | REJECTED_NON_BIRD | OFFLINE_STOP | API_ERROR_STOP | NO_PHOTO_FOUND
    total_seconds: float
    image_hash: str = ""
    duplicate_previous_run: Optional[Dict] = None
    human_correction_applied: Optional[Dict] = None
    source_photo: Optional[PhotoCandidate] = None
    vision: Optional[VisionResult] = None
    decision: Optional[DecisionOutcome] = None
    content: Optional[GeneratedContent] = None
    review: Optional[ReviewDecision] = None
    pipeline_steps: List[Dict[str, str]] = field(default_factory=list)
    agent_dialogue: List[str] = field(default_factory=list)
    step_trace: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "total_seconds": self.total_seconds,
            "image_hash": self.image_hash,
            "duplicate_previous_run": self.duplicate_previous_run,
            "human_correction_applied": self.human_correction_applied,
            "source_photo": self.source_photo.to_dict() if self.source_photo else None,
            "vision": self.vision.to_dict() if self.vision else None,
            "decision": self.decision.to_dict() if self.decision else None,
            "content": self.content.to_dict() if self.content else None,
            "review": self.review.to_dict() if self.review else None,
            "pipeline_steps": self.pipeline_steps,
            "agent_dialogue": self.agent_dialogue,
            "step_trace": self.step_trace,
        }


class BirdAgent:
    def __init__(
        self,
        project_root: Path,
        device: str = "cpu",
        ollama_model: str = "gemma4:e4b",
        min_editor_score: int = 85,
        memory_db_path: Optional[Path] = None,
    ) -> None:
        self.project_root = Path(project_root)
        self.recognizer = BioCLIPRecognizer(
            checklist_path=self.project_root / "data" / "turkey_birds_checklist.json",
            cache_path=self.project_root / "data" / "bioclip_tr_embeddings.pt",
            device=device,
        )
        self.researcher = SpeciesResearcher(
            cache_dir=self.project_root / "data" / "research_cache"
        )
        self.decision_engine = DecisionEngine()
        self.content_module = ContentAndEditorModule(
            ollama_model=ollama_model,
            min_editor_score=min_editor_score,
        )
        self.reviewer_agent = ReviewerAgent(
            min_score=min_editor_score,
            ollama_model=ollama_model,
        )
        self.memory = AgentMemory(
            db_path=memory_db_path or (self.project_root / "data" / "agent_memory.db")
        )

    def run_on_watch_folder(
        self,
        watch_folder: Path,
        use_ollama: bool = False,
        use_ollama_reviewer: bool = False,
        unload_vision_before_llm: bool = False,
        simulate_offline: bool = False,
        simulate_api_error: bool = False,
        action_override: str = "general",
        progress_cb: Optional[Callable[[str], None]] = None,
    ) -> AgentRunResult:
        """Tanimlanan klasordeki en son yuklenen fotografi bulur ve iki ajani calistirir."""
        latest = get_latest_photo(Path(watch_folder))
        if latest is None:
            return AgentRunResult(
                status="NO_PHOTO_FOUND",
                total_seconds=0.0,
                step_trace=[f"Tanimli klasorde ({watch_folder}) hicbir kus fotografi bulunamadi."],
            )
        img = Image.open(latest.path).convert("RGB")
        return self.run(
            image=img,
            source_photo=latest,
            use_ollama=use_ollama,
            use_ollama_reviewer=use_ollama_reviewer,
            unload_vision_before_llm=unload_vision_before_llm,
            simulate_offline=simulate_offline,
            simulate_api_error=simulate_api_error,
            action_override=action_override,
            progress_cb=progress_cb,
        )

    def run(
        self,
        image: Image.Image,
        source_photo: Optional[PhotoCandidate] = None,
        use_ollama: bool = False,
        use_ollama_reviewer: bool = False,
        unload_vision_before_llm: bool = False,
        simulate_offline: bool = False,
        simulate_api_error: bool = False,
        action_override: str = "general",
        record_to_memory: bool = True,
        progress_cb: Optional[Callable[[str], None]] = None,
    ) -> AgentRunResult:
        t_start = time.perf_counter()
        trace: List[str] = []
        dialogue: List[str] = []
        steps: List[Dict[str, str]] = []

        def log(msg: str) -> None:
            trace.append(msg)
            if progress_cb:
                progress_cb(msg)

        # --- ADIM 0: SQLITE AJAN HAFIZASI VE INSAN GERI BILDIRIMI KONTROLU ---
        img_hash = compute_image_hash(image)
        prev_run = self.memory.find_previous_run(img_hash)
        human_corr = self.memory.get_human_correction(img_hash)

        if human_corr:
            log(
                f"[Hafıza] Bu fotoğraf için kayıtlı insan düzeltmesi bulundu: "
                f"{human_corr['corrected_turkish']} ({human_corr['corrected_scientific']})."
            )
            steps.append(
                {
                    "stage": "1. Hafıza (SQLite)",
                    "status": "ok",
                    "detail": f"İnsan düzeltmesi uygulandı: {human_corr['corrected_turkish']}",
                }
            )
        elif prev_run:
            log(
                f"[Hafıza] Bu fotoğraf daha önce {prev_run['created_at']} tarihinde işlenmiş "
                f"(Önceki durum: {prev_run['status']})."
            )
            steps.append(
                {
                    "stage": "1. Hafıza (SQLite)",
                    "status": "warn",
                    "detail": f"Tekrar fotoğraf algılandı ({prev_run['created_at']})",
                }
            )
        else:
            log(f"[Hafıza] Yeni fotoğraf algılandı (Parmak izi: {img_hash}).")
            steps.append(
                {
                    "stage": "1. Hafıza (SQLite)",
                    "status": "ok",
                    "detail": f"Yeni fotoğraf ({img_hash})",
                }
            )

        if source_photo:
            log(
                f"Klasörden en son yüklenen fotoğraf seçildi: {source_photo.filename} "
                f"(Yüklenme: {source_photo.modified_iso})"
            )

        # --- ADIM 1: 1. AJAN — GORSEL TANIMA & NETLIK KAPISI ---
        log("[1. Ajan - Üretici] BioCLIP 1 ile görsel analiz ve netlik kontrolü yapılıyor...")
        vision = self.recognizer.predict(image)
        log(
            f"[1. Ajan] Görsel analiz tamamlandı ({vision.inference_seconds:.2f} sn) | "
            f"Kapı: {vision.gate_label} (Aves={vision.aves_probability:.2f}) | Netlik: {vision.blur_score}"
        )

        if not vision.is_bird:
            steps.append(
                {
                    "stage": "2. Görsel & Netlik",
                    "status": "fail",
                    "detail": f"Kuş değil ({vision.gate_label}, Aves={vision.aves_probability:.2f})",
                }
            )
        elif vision.is_blurry:
            steps.append(
                {
                    "stage": "2. Görsel & Netlik",
                    "status": "fail",
                    "detail": f"Fazla bulanık (Netlik={vision.blur_score})",
                }
            )
        else:
            top1 = vision.top_candidates[0]
            steps.append(
                {
                    "stage": "2. Görsel & Netlik",
                    "status": "ok",
                    "detail": f"{top1.scientific_name} (p={top1.probability:.2f}, cos={top1.cosine_similarity:.2f})",
                }
            )

        if use_ollama and unload_vision_before_llm:
            self.recognizer.unload()

        # --- ADIM 2: 1. AJAN — KAYNAK DOGRULAMA VE KARAR MEKANIZMASI ---
        if human_corr and not simulate_offline and not simulate_api_error:
            # Insan tarafindan dogrulanmis turu dogrudan GBIF/Wiki ile arastir
            corr_sci = human_corr["corrected_scientific"]
            corr_tr = human_corr["corrected_turkish"]
            log(f"[1. Ajan - Üretici] İnsan düzeltmesi ({corr_sci}) dış kaynaklarla doğrulanıyor...")
            research = self.researcher.research_species(corr_sci)
            if corr_tr:
                research.turkish_name = corr_tr
            decision = DecisionOutcome(
                status="VERIFIED",
                reason=f"Kullanıcı geri bildirimine göre '{corr_tr} ({corr_sci})' türü uygulandı ve doğrulandı.",
                rounds_evaluated=1,
                selected_candidate=vision.top_candidates[0] if vision.top_candidates else None,
                research=research,
                evaluated_log=[f"Hafızadaki insan düzeltmesi kullanıldı: {corr_tr} ({corr_sci})."],
            )
        else:
            log("[1. Ajan - Üretici] GBIF, Wikidata ve Wikipedia üzerinden tür doğrulaması yapılıyor...")
            decision = self.decision_engine.evaluate(
                vision=vision,
                researcher=self.researcher,
                simulate_offline=simulate_offline,
                simulate_api_error=simulate_api_error,
            )
        trace.extend(decision.evaluated_log)

        if decision.status != "VERIFIED" or decision.research is None:
            steps.append(
                {
                    "stage": "3. Kaynak Doğrulama",
                    "status": "fail",
                    "detail": f"Durduruldu: {decision.status}",
                }
            )
            steps.append(
                {
                    "stage": "4. 2. Ajan Denetimi",
                    "status": "skip",
                    "detail": "Önceki aşama durdurulduğu için çalıştırılmadı",
                }
            )
            total = round(time.perf_counter() - t_start, 2)
            log(f"[1. Ajan] İşlem güvenli şekilde durduruldu: {decision.status} ({total} sn).")
            if record_to_memory:
                top_sci = vision.top_candidates[0].scientific_name if vision.top_candidates else ""
                top_prob = vision.top_candidates[0].probability if vision.top_candidates else 0.0
                top_cos = vision.top_candidates[0].cosine_similarity if vision.top_candidates else 0.0
                self.memory.record_run(
                    image_hash=img_hash,
                    filename=source_photo.filename if source_photo else "yuklenen_fotograf",
                    status=decision.status,
                    predicted_scientific=top_sci,
                    confidence=top_prob,
                    cosine_similarity=top_cos,
                    blur_score=vision.blur_score,
                    reason=decision.reason,
                )
            return AgentRunResult(
                status=decision.status,
                total_seconds=total,
                image_hash=img_hash,
                duplicate_previous_run=prev_run,
                human_correction_applied=human_corr,
                source_photo=source_photo,
                vision=vision,
                decision=decision,
                pipeline_steps=steps,
                step_trace=trace,
            )

        steps.append(
            {
                "stage": "3. Kaynak Doğrulama",
                "status": "ok",
                "detail": f"{decision.research.turkish_name} ({decision.research.canonical_name}) doğrulandı",
            }
        )

        # --- ADIM 3: 1. AJAN <-> 2. AJAN GERI BILDIRIMLI DENETIM DONGUSU (MAKS 3 TUR) ---
        log("[1. Ajan → 2. Ajan] İçerik üretimi ve ikinci ajan denetim döngüsü başlatıldı...")
        final_content: Optional[GeneratedContent] = None
        final_review: Optional[ReviewDecision] = None
        reviewer_feedback_for_writer: List[str] = []

        for round_idx in range(1, MAX_EDITOR_REVISIONS + 1):
            content = self.content_module.generate(
                research=decision.research,
                use_ollama=use_ollama,
                action_id=action_override or "general",
                image=image if use_ollama else None,
                external_feedback=reviewer_feedback_for_writer if reviewer_feedback_for_writer else None,
            )
            fb_note = (
                f" (2. Ajan geri bildirimini uygulayarak)"
                if reviewer_feedback_for_writer
                else ""
            )
            dialogue.append(
                f"Tur {round_idx} | 1. Ajan (Üretici): '{decision.research.turkish_name} "
                f"({decision.research.canonical_name})' için taslak oluşturdu{fb_note} [{content.engine_used}]."
            )

            review = self.reviewer_agent.review(
                title_tr=content.title_tr,
                caption_tr=content.caption_tr,
                caption_en=content.caption_en,
                hashtags=content.hashtags,
                research=decision.research,
                revision_round=round_idx,
                use_ollama_reviewer=use_ollama_reviewer,
            )
            final_content = content
            final_review = review

            if review.approved:
                dialogue.append(
                    f"Tur {round_idx} | 2. Ajan (Denetleyici): ONAYLADI "
                    f"(Puan: {review.total_score}/100 · Motor: {review.reviewer_engine})."
                )
                break
            else:
                reviewer_feedback_for_writer = list(review.feedback)
                fb = "; ".join(review.feedback) or "Kalite eşiği sağlanamadı."
                dialogue.append(
                    f"Tur {round_idx} | 2. Ajan (Denetleyici): REDDETTİ ve 1. Ajan'a geri bildirim gönderdi "
                    f"(Puan: {review.total_score}/100) → {fb}"
                )

        assert final_content is not None and final_review is not None
        steps.append(
            {
                "stage": "4. 2. Ajan Denetimi",
                "status": "ok" if final_review.approved else "fail",
                "detail": (
                    f"ONAYLANDI ({final_review.total_score}/100, {final_review.revision_round}. tur)"
                    if final_review.approved
                    else f"REDDEDİLDİ ({final_review.total_score}/100) — paylaşım kilitli"
                ),
            }
        )

        status = "AWAITING_USER_APPROVAL" if final_review.approved else "HUMAN_REVIEW_REQUIRED"
        steps.append(
            {
                "stage": "5. Paylaşım Onayı",
                "status": "ok" if final_review.approved else "fail",
                "detail": "Kullanıcı onayına hazır" if final_review.approved else "2. Ajan reddettiği için kilitlendi",
            }
        )

        total = round(time.perf_counter() - t_start, 2)
        log(f"[Sistem] Akış tamamlandı — Durum: {status} ({total} sn).")

        if record_to_memory:
            top_prob = vision.top_candidates[0].probability if vision.top_candidates else 0.0
            top_cos = vision.top_candidates[0].cosine_similarity if vision.top_candidates else 0.0
            self.memory.record_run(
                image_hash=img_hash,
                filename=source_photo.filename if source_photo else "yuklenen_fotograf",
                status=status,
                predicted_scientific=decision.research.canonical_name,
                predicted_turkish=decision.research.turkish_name,
                confidence=top_prob,
                cosine_similarity=top_cos,
                blur_score=vision.blur_score,
                reviewer_score=final_review.total_score,
                reviewer_approved=final_review.approved,
                reviewer_rounds=final_review.revision_round,
                title_tr=final_content.title_tr,
                caption_tr=final_content.caption_tr,
                reason=decision.reason,
            )

        return AgentRunResult(
            status=status,
            total_seconds=total,
            image_hash=img_hash,
            duplicate_previous_run=prev_run,
            human_correction_applied=human_corr,
            source_photo=source_photo,
            vision=vision,
            decision=decision,
            content=final_content,
            review=final_review,
            pipeline_steps=steps,
            agent_dialogue=dialogue,
            step_trace=trace,
        )
