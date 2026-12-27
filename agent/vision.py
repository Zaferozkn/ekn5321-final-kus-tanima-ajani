"""
BioCLIP 1 tabanli yerel kus gorsel tanima modulu.
Iki asamali calisir:
  1) Taksonomi Kapisi (Aves vs. diger canli alemleri / kus olmayan sahneler)
  2) Turkiye kus turleri listesi (400 tur) uzerinde sifir-atis (zero-shot) siniflandirma
"""

from __future__ import annotations

import gc
import json
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np
import torch
import open_clip
from PIL import Image, ImageFilter


GATE_LABELS: List[Tuple[str, str]] = [
    ("Aves", "a photo of Animalia Chordata Aves bird"),
    ("Mammalia", "a photo of Animalia Chordata Mammalia mammal"),
    ("Insecta", "a photo of Animalia Arthropoda Insecta insect"),
    ("Reptilia", "a photo of Animalia Chordata Reptilia reptile"),
    ("Plantae", "a photo of Plantae plant flower tree"),
    ("Fungi", "a photo of Fungi mushroom"),
    ("Landscape", "a photo of empty landscape, building, or object with no animal"),
]



@dataclass
class CandidatePrediction:
    scientific_name: str
    english_name: str
    probability: float
    cosine_similarity: float
    tr_obs_count: int = 0

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class VisionResult:
    is_bird: bool
    gate_label: str
    aves_probability: float
    blur_score: float
    is_blurry: bool
    top_candidates: List[CandidatePrediction]
    margin_top1_top2: float
    inference_seconds: float
    model_name: str = "hf-hub:imageomics/bioclip"
    device: str = "cpu"
    notes: str = ""
    action_id: str = "general"
    action_tr: str = "doğal anında yakalandı"
    action_en: str = "captured in the wild"
    action_confidence: float = 0.0

    def to_dict(self) -> dict:
        data = asdict(self)
        data["top_candidates"] = [c.to_dict() for c in self.top_candidates]
        return data


def estimate_sharpness(image: Image.Image) -> float:
    """
    Kenar (FIND_EDGES) standart sapmasi ile fotograf netligini olcer.
    Dusuk degerler bulanik fotografi isaret eder.
    """
    gray = image.convert("L").resize((256, 256))
    edges = gray.filter(ImageFilter.FIND_EDGES)
    arr = np.asarray(edges, dtype=np.float32)
    return float(arr.std())


class BioCLIPRecognizer:
    """
    Yerel BioCLIP 1 (ViT-B/16, ~599 MB, MIT) tabanli kus tanima sinifi.
    Metin vektorlerini diske onbellekler; analiz sonrasi bellekten bosaltilabilir.
    """

    def __init__(
        self,
        checklist_path: Path,
        cache_path: Path,
        model_id: str = "hf-hub:imageomics/bioclip",
        device: str = "cpu",
    ) -> None:
        self.checklist_path = Path(checklist_path)
        self.cache_path = Path(cache_path)
        self.model_id = model_id
        self.device = device

        self.species_list: List[dict] = json.loads(
            self.checklist_path.read_text(encoding="utf-8")
        )
        self.model = None
        self.preprocess = None
        self.tokenizer = None
        self.gate_features: Optional[torch.Tensor] = None
        self.species_features: Optional[torch.Tensor] = None
        self.action_features: Optional[torch.Tensor] = None

    def load(self) -> float:
        """Modeli ve onbellekli metin vektorlerini yukler. Yukleme suresini (sn) dondurur."""
        t0 = time.perf_counter()
        if self.model is None:
            model, _, preprocess = open_clip.create_model_and_transforms(self.model_id)
            model.eval()
            model.to(self.device)
            self.model = model
            self.preprocess = preprocess
            self.tokenizer = open_clip.get_tokenizer(self.model_id)

        if self.gate_features is None or self.species_features is None:
            self._load_or_build_text_cache()


        return time.perf_counter() - t0

    def _load_or_build_text_cache(self) -> None:
        expected_count = len(self.species_list)
        if self.cache_path.exists():
            try:
                cached = torch.load(self.cache_path, map_location=self.device, weights_only=True)
                if (
                    cached.get("model_id") == self.model_id
                    and cached.get("species_count") == expected_count
                ):
                    self.gate_features = cached["gate_features"].to(self.device)
                    self.species_features = cached["species_features"].to(self.device)
                    return
            except Exception:
                pass

        with torch.no_grad():
            gate_tokens = self.tokenizer([p for _, p in GATE_LABELS]).to(self.device)
            gf = self.model.encode_text(gate_tokens)
            gf = gf / gf.norm(dim=-1, keepdim=True)
            self.gate_features = gf

            prompts = [
                f"a photo of Aves {s['scientific_name']} ({s['english_name']})"
                for s in self.species_list
            ]
            chunks = []
            batch_size = 64
            for i in range(0, len(prompts), batch_size):
                toks = self.tokenizer(prompts[i : i + batch_size]).to(self.device)
                feats = self.model.encode_text(toks)
                feats = feats / feats.norm(dim=-1, keepdim=True)
                chunks.append(feats)
            self.species_features = torch.cat(chunks, dim=0)

        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        torch.save(
            {
                "model_id": self.model_id,
                "species_count": expected_count,
                "gate_features": self.gate_features.cpu(),
                "species_features": self.species_features.cpu(),
            },
            self.cache_path,
        )

    def predict(
        self,
        image: Image.Image,
        top_k: int = 5,
        aves_threshold: float = 0.50,
        blur_threshold: float = 14.0,
    ) -> VisionResult:
        """Verilen PIL goruntusunu analiz eder ve ilk top_k aday turu dondurur."""
        if self.model is None:
            self.load()

        rgb_img = image.convert("RGB")
        sharpness = estimate_sharpness(rgb_img)
        is_blurry = sharpness < blur_threshold

        t0 = time.perf_counter()
        with torch.no_grad():
            img_tensor = self.preprocess(rgb_img).unsqueeze(0).to(self.device)
            img_feat = self.model.encode_image(img_tensor)
            img_feat = img_feat / img_feat.norm(dim=-1, keepdim=True)
            logit_scale = self.model.logit_scale.exp()

            # Asama 1: Kus varligi / Taksonomi Kapisi
            gate_logits = (logit_scale * img_feat @ self.gate_features.T).squeeze(0)
            gate_probs = gate_logits.softmax(dim=-1)
            gate_top_idx = int(torch.argmax(gate_probs).item())
            gate_label = GATE_LABELS[gate_top_idx][0]
            aves_prob = float(gate_probs[0].item())

            # Asama 2: 400 Turkiye kusu icinde sirala
            sp_cos = (img_feat @ self.species_features.T).squeeze(0)
            sp_probs = (logit_scale * sp_cos).softmax(dim=-1)
            k = min(top_k, len(self.species_list))
            top_probs, top_idxs = torch.topk(sp_probs, k)



        elapsed = time.perf_counter() - t0

        candidates: List[CandidatePrediction] = []
        for p, idx in zip(top_probs.tolist(), top_idxs.tolist()):
            sp = self.species_list[idx]
            candidates.append(
                CandidatePrediction(
                    scientific_name=sp["scientific_name"],
                    english_name=sp.get("english_name", sp["scientific_name"]),
                    probability=round(float(p), 4),
                    cosine_similarity=round(float(sp_cos[idx].item()), 4),
                    tr_obs_count=int(sp.get("tr_obs_count", 0)),
                )
            )

        margin = (
            round(candidates[0].probability - candidates[1].probability, 4)
            if len(candidates) >= 2
            else candidates[0].probability
        )
        is_bird = (gate_label == "Aves") and (aves_prob >= aves_threshold)

        notes_parts = []
        if not is_bird:
            notes_parts.append(
                f"Taksonomi kapisi gorseli kus olarak onaylamadi (en yakin sinif: {gate_label}, Aves olasiligi: {aves_prob:.2f})."
            )
        if is_blurry:
            notes_parts.append(
                f"Gorsel netlik skoru dusuk ({sharpness:.1f} < {blur_threshold}); bulaniklik tahmini etkileyebilir."
            )

        return VisionResult(
            is_bird=is_bird,
            gate_label=gate_label,
            aves_probability=round(aves_prob, 4),
            blur_score=round(sharpness, 2),
            is_blurry=is_blurry,
            top_candidates=candidates,
            margin_top1_top2=margin,
            inference_seconds=round(elapsed, 3),
            model_name=self.model_id,
            device=self.device,
            notes=" ".join(notes_parts),
            action_id="general",
            action_tr="doğal anında yakalandı",
            action_en="captured in the wild",
            action_confidence=0.0,
        )

    def unload(self) -> None:
        """Ollama cagrisi oncesi RAM'i serbest birakmak icin modeli bellekten bosaltir."""
        self.model = None
        self.preprocess = None
        self.tokenizer = None
        self.gate_features = None
        self.species_features = None
        self.action_features = None
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
