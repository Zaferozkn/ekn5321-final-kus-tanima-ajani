"""
Ucretsiz ve anahtarsiz harici biyoloji/bilgi kaynaklarindan arastirma modulu:
  - GBIF API (taksonomik gecerlilik + Turkiye gozlem kayitlari)
  - Wikipedia TR & EN REST API (ozet, yasam alani, fiziksel ozellikler)
  - Wikidata API (kesin Turkce ve Ingilizce ortak adlar)
  - iNaturalist API (takson meta verisi)
Internet kesintisi ve API hatalarini cokmeden raporlar.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Dict, List, Optional
from urllib.parse import quote

import requests


USER_AGENT = (
    "Mozilla/5.0 (compatible; Google-Agent; "
    "+https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"
)
HEADERS = {"User-Agent": USER_AGENT, "Accept": "application/json"}


@dataclass
class ResearchReport:
    queried_name: str
    gbif_valid: bool = False
    gbif_match_type: str = "NONE"
    gbif_status: str = ""
    canonical_name: str = ""
    family: str = ""
    order: str = ""
    gbif_usage_key: Optional[int] = None
    gbif_tr_occurrences: int = 0
    gbif_tr_occ_error: bool = False
    turkish_name: str = ""
    english_name: str = ""
    wiki_tr_summary: str = ""
    wiki_en_summary: str = ""
    wiki_tr_full: str = ""
    wiki_en_full: str = ""
    gbif_descriptions: List[str] = field(default_factory=list)
    scientific_papers: List[Dict[str, str]] = field(default_factory=list)
    cache_version: int = 4
    wiki_tr_url: str = ""
    wiki_en_url: str = ""
    gbif_url: str = ""
    inat_url: str = ""
    ebird_url: str = ""
    trakus_url: str = ""
    sources: List[Dict[str, str]] = field(default_factory=list)
    api_errors: List[str] = field(default_factory=list)
    offline_mode: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


class SpeciesResearcher:
    """GBIF, Wikipedia ve Wikidata uzerinden bilimsel tur arastirmasi yapar."""

    def __init__(self, cache_dir: Optional[Path] = None, timeout: int = 12) -> None:
        self.cache_dir = Path(cache_dir) if cache_dir else None
        if self.cache_dir:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.timeout = timeout

    def _safe_get(self, url: str, params: Optional[dict] = None) -> tuple[Optional[dict], Optional[str]]:
        try:
            resp = requests.get(url, params=params, headers=HEADERS, timeout=self.timeout)
            if resp.status_code == 404:
                return None, None
            resp.raise_for_status()
            return resp.json(), None
        except requests.exceptions.ConnectionError as exc:
            return None, f"CONNECTION_ERROR: {exc}"
        except requests.exceptions.Timeout:
            return None, f"TIMEOUT: {url}"
        except requests.exceptions.HTTPError as exc:
            return None, f"HTTP_ERROR: {exc}"
        except Exception as exc:
            return None, f"ERROR: {exc}"

    @staticmethod
    def _reconstruct_openalex_abstract(inv_index: Optional[dict], max_words: int = 80) -> str:
        if not inv_index or not isinstance(inv_index, dict):
            return ""
        positions = []
        for word, idxs in inv_index.items():
            for i in idxs:
                positions.append((i, word))
        positions.sort(key=lambda x: x[0])
        return " ".join(w for _, w in positions[:max_words]).strip()

    def _fetch_openalex_papers(self, scientific_name: str, limit: int = 3) -> List[Dict[str, str]]:
        """OpenAlex ucretsiz akademik literatur API'sinden hakemli ornitoloji makalelerini ceker."""
        data, err = self._safe_get(
            "https://api.openalex.org/works",
            params={
                "filter": f'title.search:"{scientific_name}",has_abstract:true',
                "sort": "cited_by_count:desc",
                "per-page": limit,
            },
        )
        if not err and data and not (data.get("results") or []):
            # Baslikta tam eslesme yoksa ozel isimle baslikta (abstract opsiyonel) ara
            data, err = self._safe_get(
                "https://api.openalex.org/works",
                params={
                    "filter": f'title.search:"{scientific_name}"',
                    "sort": "cited_by_count:desc",
                    "per-page": limit,
                },
            )
        if err or not data:
            return []
        papers: List[Dict[str, str]] = []
        for w in (data.get("results") or [])[:limit]:
            title = (w.get("title") or "").strip()
            year = str(w.get("publication_year") or "")
            doi = (w.get("doi") or w.get("id") or "").strip()
            journal = (
                ((w.get("primary_location") or {}).get("source") or {}).get("display_name")
                or "Akademik Yayın"
            )
            abstract = self._reconstruct_openalex_abstract(w.get("abstract_inverted_index"), max_words=90)
            if title:
                papers.append(
                    {
                        "title": title,
                        "year": year,
                        "journal": journal,
                        "url": doi,
                        "abstract": abstract,
                    }
                )
        return papers

    def _fetch_gbif_descriptions(self, usage_key: int, limit: int = 4) -> List[str]:
        """GBIF tur aciklamalari (habitat, ekoloji, beslenme) bilimsel kayitlarini ceker."""
        data, err = self._safe_get(
            f"https://api.gbif.org/v1/species/{usage_key}/descriptions",
            params={"limit": 12},
        )
        if err or not data:
            return []
        out: List[str] = []
        for item in data.get("results") or []:
            desc = (item.get("description") or "").strip()
            lang = (item.get("language") or "eng").lower()
            if len(desc) >= 40 and lang in ("eng", "en", "tur", "tr", ""):
                out.append(desc[:450])
            if len(out) >= limit:
                break
        return out

    def _fetch_wiki_extract(self, lang: str, title: str, max_chars: int = 2400) -> str:
        """Wikipedia Action API uzerinden turun beslenme, yasam alani ve davranis iceren detayli metnini ceker."""
        if not title:
            return ""
        data, err = self._safe_get(
            f"https://{lang}.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "prop": "extracts",
                "explaintext": 1,
                "exchars": max_chars,
                "redirects": 1,
                "titles": title,
                "format": "json",
            },
        )
        if err or not data:
            return ""
        pages = (data.get("query") or {}).get("pages") or {}
        for page in pages.values():
            ext = page.get("extract", "")
            if ext:
                return ext.strip()
        return ""

    def research_species(
        self,
        scientific_name: str,
        fallback_english_name: str = "",
        simulate_offline: bool = False,
        simulate_api_error: bool = False,
    ) -> ResearchReport:
        report = ResearchReport(
            queried_name=scientific_name,
            canonical_name=scientific_name,
            english_name=fallback_english_name or scientific_name,
        )

        if simulate_offline:
            report.offline_mode = True
            report.api_errors.append("OFFLINE_SIMULATED: Internet baglantisi yok.")
            return report

        if simulate_api_error:
            report.api_errors.append("API_ERROR_SIMULATED: Harici kaynak API HTTP 503 hatasi dondurdu.")
            return report

        # Onbellek kontrolu
        cache_file = None
        if self.cache_dir:
            safe_slug = scientific_name.lower().replace(" ", "_")
            cache_file = self.cache_dir / f"{safe_slug}.json"
            if cache_file.exists():
                try:
                    data = json.loads(cache_file.read_text(encoding="utf-8"))
                    if data.get("cache_version", 1) >= 4:
                        return ResearchReport(**data)
                except Exception:
                    pass

        # 1. GBIF Taksonomi Dogrulama (/species/match)
        gbif_data, err = self._safe_get(
            "https://api.gbif.org/v1/species/match",
            params={"name": scientific_name, "kingdom": "Animalia"},
        )
        if err:
            report.api_errors.append(f"GBIF match: {err}")
            if "CONNECTION_ERROR" in err:
                report.offline_mode = True
                return report
        elif gbif_data:
            match_type = gbif_data.get("matchType", "NONE")
            rank = gbif_data.get("rank", "")
            status = gbif_data.get("status", "")
            report.gbif_match_type = match_type
            report.gbif_status = status
            if match_type in ("EXACT", "FUZZY") and rank == "SPECIES":
                report.gbif_valid = True
                report.canonical_name = gbif_data.get("canonicalName", scientific_name)
                report.family = gbif_data.get("family", "")
                report.order = gbif_data.get("order", "")
                report.gbif_usage_key = gbif_data.get("usageKey")
                if report.gbif_usage_key:
                    report.gbif_url = f"https://www.gbif.org/species/{report.gbif_usage_key}"
                    report.sources.append(
                        {"name": "GBIF Backbone Taxonomy", "url": report.gbif_url}
                    )
                    # 1b. GBIF Turkiye gozlem sayisi (taksonomik gecerlilikten AYRI)
                    occ_data, occ_err = self._safe_get(
                        "https://api.gbif.org/v1/occurrence/search",
                        params={"taxonKey": report.gbif_usage_key, "country": "TR", "limit": 0},
                    )
                    if occ_err:
                        report.gbif_tr_occ_error = True
                        report.api_errors.append(f"GBIF TR occurrence: {occ_err}")
                    elif occ_data:
                        report.gbif_tr_occurrences = int(occ_data.get("count", 0))
                    report.gbif_descriptions = self._fetch_gbif_descriptions(report.gbif_usage_key)

        # 2. Wikipedia EN REST API (ozet + wikibase_item Q-ID)
        wiki_qid = None
        en_slug = quote(report.canonical_name.replace(" ", "_"))
        en_wiki, en_err = self._safe_get(
            f"https://en.wikipedia.org/api/rest_v1/page/summary/{en_slug}"
        )
        if en_err:
            report.api_errors.append(f"Wikipedia EN: {en_err}")
        elif en_wiki and en_wiki.get("extract"):
            report.wiki_en_summary = en_wiki.get("extract", "").strip()
            report.wiki_en_url = (en_wiki.get("content_urls", {}).get("desktop", {}) or {}).get("page", "")
            if en_wiki.get("title"):
                report.english_name = en_wiki["title"]
            wiki_qid = en_wiki.get("wikibase_item")
            if report.wiki_en_url:
                report.sources.append({"name": "Wikipedia (EN)", "url": report.wiki_en_url})
            en_title = en_wiki.get("title") or report.canonical_name
            report.wiki_en_full = self._fetch_wiki_extract("en", en_title, max_chars=2400)

        # 3. Wikidata ile kesin Turkce ad + Wikipedia TR sayfasi
        tr_title_from_wd = None
        if wiki_qid:
            wd_data, wd_err = self._safe_get(
                "https://www.wikidata.org/w/api.php",
                params={
                    "action": "wbgetentities",
                    "ids": wiki_qid,
                    "props": "labels|sitelinks|claims",
                    "languages": "tr|en",
                    "format": "json",
                },
            )
            if wd_err:
                report.api_errors.append(f"Wikidata: {wd_err}")
            elif wd_data:
                ent = (wd_data.get("entities") or {}).get(wiki_qid, {})
                tr_lbl = ((ent.get("labels") or {}).get("tr") or {}).get("value")
                en_lbl = ((ent.get("labels") or {}).get("en") or {}).get("value")
                if tr_lbl:
                    report.turkish_name = tr_lbl
                if en_lbl and not report.english_name:
                    report.english_name = en_lbl
                tr_site = ((ent.get("sitelinks") or {}).get("trwiki") or {}).get("title")
                if tr_site:
                    tr_title_from_wd = tr_site
                ebird_claims = (ent.get("claims") or {}).get("P3444") or []
                if ebird_claims:
                    ebird_code = (
                        (ebird_claims[0].get("mainsnak") or {})
                        .get("datavalue", {})
                        .get("value", "")
                    )
                    if ebird_code:
                        report.ebird_url = f"https://ebird.org/species/{ebird_code}"
                        report.sources.append(
                            {"name": f"eBird (Cornell Lab — {ebird_code})", "url": report.ebird_url}
                        )

        # 4. Wikipedia TR REST API
        tr_query = tr_title_from_wd or report.canonical_name
        tr_slug = quote(tr_query.replace(" ", "_"))
        tr_wiki, tr_err = self._safe_get(
            f"https://tr.wikipedia.org/api/rest_v1/page/summary/{tr_slug}"
        )
        if tr_err:
            report.api_errors.append(f"Wikipedia TR: {tr_err}")
        elif tr_wiki and tr_wiki.get("extract"):
            report.wiki_tr_summary = tr_wiki.get("extract", "").strip()
            report.wiki_tr_url = (tr_wiki.get("content_urls", {}).get("desktop", {}) or {}).get("page", "")
            if not report.turkish_name and tr_wiki.get("title"):
                report.turkish_name = tr_wiki["title"]
            if report.wiki_tr_url:
                report.sources.append({"name": "Vikipedi (TR)", "url": report.wiki_tr_url})
            tr_title = tr_wiki.get("title") or tr_query
            report.wiki_tr_full = self._fetch_wiki_extract("tr", tr_title, max_chars=2400)

        if not report.turkish_name:
            report.turkish_name = report.english_name or report.canonical_name
        if report.gbif_valid and report.turkish_name:
            report.trakus_url = (
                f"https://www.trakus.org/kods_bird/uye/?fsx=2fsdl17@d&tur={quote(report.turkish_name)}"
            )
            report.sources.append(
                {"name": "Trakuş (Türkiye Kuşları Tür Kaydı)", "url": report.trakus_url}
            )

        # 5. iNaturalist Takson Bilgisi
        inat_data, inat_err = self._safe_get(
            "https://api.inaturalist.org/v1/taxa",
            params={"q": report.canonical_name, "rank": "species", "per_page": 1},
        )
        if inat_err:
            report.api_errors.append(f"iNaturalist: {inat_err}")
        elif inat_data and inat_data.get("results"):
            t0 = inat_data["results"][0]
            if t0.get("name", "").lower() == report.canonical_name.lower():
                report.inat_url = f"https://www.inaturalist.org/taxa/{t0['id']}"
                report.sources.append({"name": "iNaturalist Taxa", "url": report.inat_url})

        # 6. OpenAlex Hakemli Bilimsel Literatur (Ornitoloji Makaleleri)
        if report.gbif_valid:
            papers = self._fetch_openalex_papers(report.canonical_name, limit=3)
            report.scientific_papers = papers
            for p in papers[:2]:
                if p.get("url"):
                    short_title = p["title"][:75] + ("..." if len(p["title"]) > 75 else "")
                    report.sources.append(
                        {
                            "name": f"Bilimsel Yayın ({p['journal']}, {p['year']}): {short_title}",
                            "url": p["url"],
                        }
                    )

        if cache_file and report.gbif_valid and not report.api_errors:
            cache_file.write_text(
                json.dumps(report.to_dict(), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

        return report
