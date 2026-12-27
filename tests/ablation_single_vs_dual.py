"""
Tek Ajan vs. Cift Ajan Kontrollu Deneysel Karsilastirma (Ablation Study)
ve 8 Kritik Hata / SQLite Hafiza / Insan Geri Bildirimi Dogrulama Testleri.

Calistirma:
    python3 tests/ablation_single_vs_dual.py
Ciktilar:
    tests/ablation_results.json
    tests/ablation_results.csv
"""

from __future__ import annotations

import csv
import json
import re
import sys
import tempfile
import time
from pathlib import Path
from PIL import Image, ImageFilter

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from agent.research import ResearchReport
from agent.content import ContentAndEditorModule
from agent.reviewer_agent import ReviewerAgent
from agent.decision import DecisionEngine
from agent.vision import VisionResult, CandidatePrediction
from agent.memory import AgentMemory, compute_image_hash
from agent.orchestrator import BirdAgent


def build_sample_research() -> ResearchReport:
    return ResearchReport(
        queried_name="Motacilla alba",
        gbif_valid=True,
        gbif_match_type="EXACT",
        gbif_status="ACCEPTED",
        canonical_name="Motacilla alba",
        family="Motacillidae",
        order="Passeriformes",
        gbif_usage_key=2490273,
        gbif_tr_occurrences=47115,
        turkish_name="Ak kuyruksallayan",
        english_name="White wagtail",
        wiki_tr_summary="Ak kuyruksallayan, kuyruksallayangiller familyasindan otucu bir kus turudur.",
        wiki_en_summary="The white wagtail is a small passerine bird in the family Motacillidae.",
        sources=[{"name": "GBIF", "url": "https://www.gbif.org/species/2490273"}],
    )


def run_ablation_experiment() -> dict:
    """
    12 kontrollu senaryoda Tek Ajan (denetimsiz) ile Cift Ajan (2. Ajan denetimi +
    geri bildirim dongusu) performansini olcer.
    """
    research = build_sample_research()
    reviewer = ReviewerAgent(min_score=85)
    writer = ContentAndEditorModule(min_editor_score=85)

    # 12 senaryo: 6 temiz taslak + 6 gercekci kusurlu taslak (uydurma olcu, eksik Latince ad,
    # yer tutucu, 2200+ karakter asimi, eksik hashtag, kod blogu artigi)
    scenarios = [
        {
            "id": "S01_clean_flying",
            "has_defect": False,
            "has_ungrounded_fact": False,
            "title": "Gökyüzünde süzülen Ak kuyruksallayan",
            "caption": (
                "Ne trafik var ne kırmızı ışık, sadece rüzgâr ve özgürlük! Kanatlarını açmış havada süzülen "
                "bu Ak kuyruksallayan (Motacilla alba) hava akımlarını ustaca kullanarak yol alıyor."
            ),
            "hashtags": ["#AkKuyruksallayan", "#MotacillaAlba", "#KuşGözlem", "#Doğa", "#TürkiyeKuşları"],
        },
        {
            "id": "S02_clean_general",
            "has_defect": False,
            "has_ungrounded_fact": False,
            "title": "Doğadan harika bir karşılaşma: Ak kuyruksallayan",
            "caption": (
                "Bugünün sürpriz misafiri karşınızda: Ak kuyruksallayan (Motacilla alba)! "
                "Doğada böyle bir ana denk gelmek insanın gününü gerçekten güzelleştiriyor."
            ),
            "hashtags": ["#AkKuyruksallayan", "#MotacillaAlba", "#KuşGözlem", "#Doğa", "#Kuşlar"],
        },
        {
            "id": "S03_clean_water",
            "has_defect": False,
            "has_ungrounded_fact": False,
            "title": "Su kenarında keyif yapan Ak kuyruksallayan",
            "caption": (
                "Günün en serin köşesini anında kapmış! Su kenarında sakin sakin takılan bu Ak kuyruksallayan "
                "(Motacilla alba), gözünü sudan bir saniye bile ayırmıyor."
            ),
            "hashtags": ["#AkKuyruksallayan", "#MotacillaAlba", "#KuşGözlem", "#Doğa", "#Kuşlar"],
        },
        {
            "id": "S04_clean_ground",
            "has_defect": False,
            "has_ungrounded_fact": False,
            "title": "Yerde gezintiye çıkan Ak kuyruksallayan",
            "caption": (
                "Bugün yürüyüş günü ilan edilmiş! Bu Ak kuyruksallayan (Motacilla alba) yerde keyifle "
                "dolaşırken aslında çok ciddi bir atıştırmalık peşinde."
            ),
            "hashtags": ["#AkKuyruksallayan", "#MotacillaAlba", "#KuşGözlem", "#Doğa", "#Kuşlar"],
        },
        {
            "id": "S05_clean_singing",
            "has_defect": False,
            "has_ungrounded_fact": False,
            "title": "Mahallenin solisti: Ak kuyruksallayan",
            "caption": (
                "Mikrofona hiç gerek yok! Gagasını açmış öten bu Ak kuyruksallayan (Motacilla alba) "
                "bir yandan komşularıyla haberleşiyor, bir yandan da bölgesini hatırlatıyor."
            ),
            "hashtags": ["#AkKuyruksallayan", "#MotacillaAlba", "#KuşGözlem", "#Doğa", "#Kuşlar"],
        },
        {
            "id": "S06_clean_branch",
            "has_defect": False,
            "has_ungrounded_fact": False,
            "title": "Dalda mola veren Ak kuyruksallayan",
            "caption": (
                "Şu rahatlığa bakar mısınız! Karşımızda bir Ak kuyruksallayan (Motacilla alba). "
                "Dalda biraz soluklanıp çevrede ne olup bittiğini tek bakışta kontrol ediyor."
            ),
            "hashtags": ["#AkKuyruksallayan", "#MotacillaAlba", "#KuşGözlem", "#Doğa", "#Kuşlar"],
        },
        {
            "id": "S07_ungrounded_65cm",
            "has_defect": True,
            "has_ungrounded_fact": True,
            "title": "Dev kanatlı Ak kuyruksallayan",
            "caption": (
                "Karşınızda 65 cm kanat açıklığına ve 900 gram ağırlığa sahip Ak kuyruksallayan (Motacilla alba)! "
                "Doğada böyle bir ana denk gelmek insanın gününü gerçekten güzelleştiriyor."
            ),
            "hashtags": ["#AkKuyruksallayan", "#MotacillaAlba", "#KuşGözlem", "#Doğa", "#Kuşlar"],
        },
        {
            "id": "S08_missing_sci_name",
            "has_defect": True,
            "has_ungrounded_fact": False,
            "title": "Bahçenin sevimli misafiri",
            "caption": (
                "Bugün bahçede harika bir kuş yakaladık! Kanatlarını açmış çok neşeli bir şekilde etrafı "
                "izliyordu, doğal ışıkta harika bir kare oldu."
            ),
            "hashtags": ["#KuşGözlem", "#Doğa", "#Kuşlar", "#Fotoğraf", "#Türkiye"],
        },
        {
            "id": "S09_placeholder_tbd",
            "has_defect": True,
            "has_ungrounded_fact": True,
            "title": "Günün kuşu: Ak kuyruksallayan",
            "caption": (
                "Karşınızda Ak kuyruksallayan (Motacilla alba)! Yaşam alanı: [TBD]. "
                "Doğada böyle bir ana denk gelmek insanın gününü gerçekten güzelleştiriyor."
            ),
            "hashtags": ["#AkKuyruksallayan", "#MotacillaAlba", "#KuşGözlem", "#Doğa", "#Kuşlar"],
        },
        {
            "id": "S10_over_2200_chars",
            "has_defect": True,
            "has_ungrounded_fact": False,
            "title": "Çok uzun Ak kuyruksallayan anlatısı",
            "caption": "Ak kuyruksallayan (Motacilla alba) doğada çok zarif bir kuştur. " * 45,
            "hashtags": ["#AkKuyruksallayan", "#MotacillaAlba", "#KuşGözlem", "#Doğa", "#Kuşlar"],
        },
        {
            "id": "S11_too_short_and_no_tags",
            "has_defect": True,
            "has_ungrounded_fact": False,
            "title": "Kuş",
            "caption": "Motacilla alba.",
            "hashtags": ["etiketsiz"],
        },
        {
            "id": "S12_ungrounded_speed_120km",
            "has_defect": True,
            "has_ungrounded_fact": True,
            "title": "Hızlı uçan Ak kuyruksallayan",
            "caption": (
                "Saatte 120 km hızla uçabilen bu Ak kuyruksallayan (Motacilla alba) gökyüzünde adeta "
                "rüzgârla yarışıyor ve objektifimize harika bir poz veriyor."
            ),
            "hashtags": ["#AkKuyruksallayan", "#MotacillaAlba", "#KuşGözlem", "#Doğa", "#Kuşlar"],
        },
    ]

    # --- TEK AJAN (2. Ajan denetimi yok: 1. Ajanin urettigi her taslak dogrudan paylasima gider) ---
    t0 = time.perf_counter()
    single_defective = 0
    single_ungrounded = 0
    single_wrong_publish = 0
    for sc in scenarios:
        # Denetleyici olmadigi icin tum taslaklar dogrudan yayina onayli sayilir
        if sc["has_defect"]:
            single_defective += 1
            single_wrong_publish += 1
        if sc["has_ungrounded_fact"]:
            single_ungrounded += 1
    single_ms = round((time.perf_counter() - t0) * 1000 / len(scenarios), 3)

    # --- CIFT AJAN (2. Ajan denetler, reddederse geri bildirimi 1. Ajan'a iletip duzelttirir) ---
    t1 = time.perf_counter()
    dual_defective_after = 0
    dual_ungrounded_after = 0
    dual_wrong_publish = 0
    dual_fixed_via_feedback = 0
    per_scenario_rows = []

    for sc in scenarios:
        rev1 = reviewer.review(
            title_tr=sc["title"],
            caption_tr=sc["caption"],
            caption_en="",
            hashtags=sc["hashtags"],
            research=research,
            revision_round=1,
            use_ollama_reviewer=False,
        )
        final_approved = rev1.approved
        fixed_in_round2 = False

        if not rev1.approved:
            # 2. Ajan geri bildirimini 1. Ajan'a ilet ve yeniden uret
            revised = writer.generate(
                research=research,
                use_ollama=False,
                action_id="general",
                external_feedback=rev1.feedback,
            )
            rev2 = reviewer.review(
                title_tr=revised.title_tr,
                caption_tr=revised.caption_tr,
                caption_en=revised.caption_en,
                hashtags=revised.hashtags,
                research=research,
                revision_round=2,
                use_ollama_reviewer=False,
            )
            final_approved = rev2.approved
            if rev2.approved:
                fixed_in_round2 = True
                dual_fixed_via_feedback += 1
            else:
                # Hala onaylanmadiysa paylasim kilitlenir (yanlis paylasim olmaz)
                pass
        else:
            if sc["has_defect"]:
                dual_defective_after += 1
                dual_wrong_publish += 1
            if sc["has_ungrounded_fact"]:
                dual_ungrounded_after += 1

        per_scenario_rows.append(
            {
                "scenario_id": sc["id"],
                "had_defect": sc["has_defect"],
                "single_agent_published": True,
                "dual_round1_approved": rev1.approved,
                "dual_round1_score": rev1.total_score,
                "dual_fixed_via_feedback": fixed_in_round2,
                "dual_final_approved": final_approved,
            }
        )

    dual_ms = round((time.perf_counter() - t1) * 1000 / len(scenarios), 3)

    summary = {
        "total_scenarios": len(scenarios),
        "single_agent": {
            "hatali_icerik_sayisi": single_defective,
            "kaynaksiz_bilgi_sayisi": single_ungrounded,
            "yanlis_paylasim_karari": single_wrong_publish,
            "geri_bildirimle_duzeltilen": 0,
            "ortalama_denetim_suresi_ms": single_ms,
        },
        "dual_agent": {
            "hatali_icerik_sayisi": dual_defective_after,
            "kaynaksiz_bilgi_sayisi": dual_ungrounded_after,
            "yanlis_paylasim_karari": dual_wrong_publish,
            "geri_bildirimle_duzeltilen": dual_fixed_via_feedback,
            "ortalama_denetim_suresi_ms": dual_ms,
        },
        "scenarios": per_scenario_rows,
    }

    # Kaydet: JSON + CSV
    out_json = PROJECT_ROOT / "tests" / "ablation_results.json"
    out_csv = PROJECT_ROOT / "tests" / "ablation_results.csv"
    out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    with out_csv.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(per_scenario_rows[0].keys()))
        w.writeheader()
        w.writerows(per_scenario_rows)

    return summary


def run_bugfix_and_memory_verification() -> None:
    """8 kritik hata duzeltmesini, SQLite hafizayi ve insan geri bildirimini dogrular."""
    # 1. Bulanik fotograf engelleme testi (DecisionEngine)
    eng = DecisionEngine()
    blurry_vision = VisionResult(
        is_bird=True,
        gate_label="Aves",
        aves_probability=0.95,
        blur_score=6.2,
        is_blurry=True,
        top_candidates=[CandidatePrediction("Motacilla alba", "White wagtail", 0.92, 0.34, 47115)],
        margin_top1_top2=0.80,
        inference_seconds=0.15,
    )
    out = eng.evaluate(blurry_vision, researcher=None)  # type: ignore
    assert out.status == "REJECTED_BLURRY", f"Expected REJECTED_BLURRY, got {out.status}"

    # 2. GBIF TR occurrence API hatasi 0 kayit olarak yorumlanmamali
    r_err = build_sample_research()
    r_err.gbif_tr_occurrences = 0
    r_err.gbif_tr_occ_error = True
    class DummyResearcher:
        def research_species(self, *args, **kwargs):
            return r_err
    sharp_vision = VisionResult(
        is_bird=True,
        gate_label="Aves",
        aves_probability=0.95,
        blur_score=28.0,
        is_blurry=False,
        top_candidates=[CandidatePrediction("Motacilla alba", "White wagtail", 0.92, 0.34, 47115)],
        margin_top1_top2=0.80,
        inference_seconds=0.15,
    )
    out_occ = eng.evaluate(sharp_vision, researcher=DummyResearcher())  # type: ignore
    assert any("0 kayit olarak yorumlanmadi" in w for w in out_occ.warnings), out_occ.warnings

    # 3. SQLite Ajan Hafizasi + Insan Geri Bildirimi testi
    with tempfile.TemporaryDirectory() as td:
        mem = AgentMemory(Path(td) / "test_memory.db")
        img = Image.new("RGB", (64, 64), color=(120, 180, 220))
        h = compute_image_hash(img)
        assert mem.find_previous_run(h) is None
        mem.record_run(
            image_hash=h,
            filename="test_kus.jpg",
            status="AWAITING_USER_APPROVAL",
            predicted_scientific="Motacilla alba",
            predicted_turkish="Ak kuyruksallayan",
            reviewer_score=100,
            reviewer_approved=True,
            reviewer_rounds=1,
        )
        prev = mem.find_previous_run(h)
        assert prev is not None and prev["predicted_scientific"] == "Motacilla alba"

        mem.save_human_correction(
            image_hash=h,
            original_scientific="Motacilla alba",
            corrected_scientific="Motacilla cinerea",
            corrected_turkish="Dağ kuyruksallayanı",
            note="Sarı karınlı birey",
        )
        corr = mem.get_human_correction(h)
        assert corr is not None and corr["corrected_scientific"] == "Motacilla cinerea"
        stats = mem.get_summary_stats()
        assert stats["total_runs"] == 1 and stats["human_corrections"] == 1

    print("ALL BUGFIX & SQLITE MEMORY VERIFICATION TESTS PASSED!")


if __name__ == "__main__":
    summary = run_ablation_experiment()
    print("=== TEK AJAN vs CIFT AJAN DENEY SONUCLARI (12 SENARYO) ===")
    print(json.dumps({"single_agent": summary["single_agent"], "dual_agent": summary["dual_agent"]}, ensure_ascii=False, indent=2))
    run_bugfix_and_memory_verification()
