"""
Uctan uca gercek deney ve sinir-durum test paketi.
"""

from __future__ import annotations

import csv
import json
import sys
from io import BytesIO
from pathlib import Path

import requests
from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from agent.orchestrator import BirdAgent
from agent.instagram_prep import create_ready_to_post_zip

UA = "Mozilla/5.0 (compatible; Google-Agent; +https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"
IMG_DIR = PROJECT_ROOT / "tests" / "sample_images"


def ensure_out_of_scope_image() -> Path:
    dest = IMG_DIR / "out_of_scope_cardinal.jpg"
    if dest.exists() and dest.stat().st_size > 1000:
        return dest
    r = requests.get(
        "https://api.inaturalist.org/v1/taxa",
        params={"q": "Cardinalis cardinalis", "rank": "species", "per_page": 1},
        headers={"User-Agent": UA},
        timeout=20,
    ).json()
    url = r["results"][0]["default_photo"]["medium_url"]
    img_bytes = requests.get(url, headers={"User-Agent": UA}, timeout=20).content
    Image.open(BytesIO(img_bytes)).convert("RGB").save(dest, format="JPEG", quality=92)
    return dest


def main() -> None:
    oos_path = ensure_out_of_scope_image()

    agent = BirdAgent(project_root=PROJECT_ROOT, device="cpu")
    load_sec = agent.recognizer.load()
    print(f"BioCLIP 1 + 400 TR kus vektoru hazirlandi ({load_sec:.2f} sn).")

    scenarios = [
        ("standard", "Motacilla alba", "Ak kuyruksallayan", IMG_DIR / "motacilla_alba.jpg", False, False),
        ("standard", "Erithacus rubecula", "Kızılgerdan", IMG_DIR / "erithacus_rubecula.jpg", False, False),
        ("standard", "Fringilla coelebs", "İspinoz", IMG_DIR / "fringilla_coelebs.jpg", False, False),
        ("standard", "Falco tinnunculus", "Kerkenez", IMG_DIR / "falco_tinnunculus.jpg", False, False),
        ("standard", "Falco naumanni", "Küçük kerkenez", IMG_DIR / "falco_naumanni.jpg", False, False),
        ("standard", "Pica pica", "Saksağan", IMG_DIR / "pica_pica.jpg", False, False),
        ("standard", "Passer domesticus", "Serçe", IMG_DIR / "passer_domesticus.jpg", False, False),
        ("standard", "Parus major", "Büyük baştankara", IMG_DIR / "parus_major.jpg", False, False),
        ("standard", "Phalacrocorax carbo", "Karabatak", IMG_DIR / "phalacrocorax_carbo.jpg", False, False),
        ("standard", "Ardea cinerea", "Gri balıkçıl", IMG_DIR / "ardea_cinerea.jpg", False, False),
        ("blurred", "Motacilla alba", "Bulanık Ak kuyruksallayan", IMG_DIR / "motacilla_alba_blurred.jpg", False, False),
        ("distant", "Fringilla coelebs", "Uzakta İspinoz", IMG_DIR / "distant_fringilla_coelebs.jpg", False, False),
        ("multi_bird", "Motacilla alba + Cuculus canorus", "İki Kuş (Kuyruksallayan+Guguk)", IMG_DIR / "multi_bird_wagtail_cuckoo.jpg", False, False),
        ("non_bird", "NON_BIRD", "Kuş Değil (Kedi)", IMG_DIR / "non_bird_cat.jpg", False, False),
        ("out_of_scope", "Cardinalis cardinalis (TR Dışı)", "Kapsam Dışı Tür (Kuzey Kardinali)", oos_path, False, False),
        ("offline", "Motacilla alba", "İnternet Kesintisi Testi", IMG_DIR / "motacilla_alba.jpg", True, False),
        ("api_error", "Motacilla alba", "Kaynak API Hatası Testi", IMG_DIR / "motacilla_alba.jpg", False, True),
    ]

    records = []
    std_top1 = std_top3 = std_top5 = std_n = 0
    std_times = []

    for cat, exp_sci, label, path, offline, api_err in scenarios:
        img = Image.open(path).convert("RGB")
        res = agent.run(
            image=img,
            use_ollama=False,
            unload_vision_before_llm=False,
            simulate_offline=offline,
            simulate_api_error=api_err,
        )
        top1_cand = res.vision.top_candidates[0] if res.vision.top_candidates else None
        top3_scis = [c.scientific_name for c in res.vision.top_candidates[:3]]
        top5_scis = [c.scientific_name for c in res.vision.top_candidates[:5]]

        pred_sci = top1_cand.scientific_name if top1_cand else ""
        pred_prob = top1_cand.probability if top1_cand else 0.0
        pred_cos = top1_cand.cosine_similarity if top1_cand else 0.0

        if cat == "standard":
            std_n += 1
            std_times.append(res.total_seconds)
            if pred_sci == exp_sci:
                std_top1 += 1
            if exp_sci in top3_scis:
                std_top3 += 1
            if exp_sci in top5_scis:
                std_top5 += 1

        if cat == "standard" and exp_sci == "Motacilla alba" and res.content and res.decision.research:
            zip_bytes = create_ready_to_post_zip(img, res.content, res.decision.research, res.to_dict())
            (PROJECT_ROOT / "output_samples" / "ornek_motacilla_alba_instagram.zip").write_bytes(zip_bytes)

        row = {
            "category": cat,
            "label": label,
            "expected_sci": exp_sci,
            "agent_status": res.status,
            "gate_label": res.vision.gate_label,
            "aves_prob": res.vision.aves_probability,
            "pred_top1_sci": pred_sci,
            "pred_top1_prob": pred_prob,
            "pred_top1_cos": pred_cos,
            "in_top3": exp_sci in top3_scis,
            "in_top5": exp_sci in top5_scis,
            "gbif_valid": res.decision.research.gbif_valid if res.decision.research else False,
            "gbif_tr_count": res.decision.research.gbif_tr_occurrences if res.decision.research else 0,
            "resolved_tr_name": res.decision.research.turkish_name if res.decision.research else "",
            "editor_score": res.content.editor.total_score if res.content else 0,
            "vision_sec": res.vision.inference_seconds,
            "total_sec": res.total_seconds,
            "warnings": " | ".join(res.decision.warnings),
        }
        records.append(row)
        print(
            f"[{cat:12s}] {label:32s} -> status={res.status:17s} | "
            f"pred={pred_sci:20s} (p={pred_prob:.2f}, cos={pred_cos:.3f}) | "
            f"TR='{row['resolved_tr_name']}' | ed={row['editor_score']} | t={res.total_seconds:.2f}s"
        )

    summary = {
        "standard_count": std_n,
        "top1_accuracy": f"{std_top1}/{std_n} ({100*std_top1/std_n:.1f}%)",
        "top3_accuracy": f"{std_top3}/{std_n} ({100*std_top3/std_n:.1f}%)",
        "top5_accuracy": f"{std_top5}/{std_n} ({100*std_top5/std_n:.1f}%)",
        "avg_total_sec_standard": round(sum(std_times) / max(len(std_times), 1), 2),
        "records": records,
    }

    (PROJECT_ROOT / "tests" / "test_results.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with open(PROJECT_ROOT / "tests" / "test_results.csv", "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(records[0].keys()))
        writer.writeheader()
        writer.writerows(records)

    print("\n=== FULL AGENT TEST SUMMARY ===")
    print(json.dumps({k: v for k, v in summary.items() if k != "records"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
