"""
Turkce Streamlit Arayuzu — Iki Ajanli Otonom Kus Tanima,
Otomatik Klasor Izleme (Yeni Fotograf Gelince Kendiliginden Analiz),
Windows Dosya Gezgini Secici, Mobil Wi-Fi Erisimi ve Instagram Onay Sistemi.
Akdeniz Universitesi — Veri Analitigi Yuksek Lisans Final Odevi (Zafer Ozkan)
"""

from __future__ import annotations

import io
import json
import socket
import subprocess
import sys
from pathlib import Path

import streamlit as st
from PIL import Image

from agent.orchestrator import BirdAgent
from agent.folder_watcher import (
    load_saved_watch_folder,
    save_watch_folder,
    list_folder_photos,
    get_latest_photo,
    PhotoCandidate,
)
from agent.instagram_prep import (
    prepare_instagram_jpeg,
    create_ready_to_post_zip,
)
from agent.instagram_publisher import InstagramPublisher


PROJECT_ROOT = Path(__file__).resolve().parent
CONFIG_PATH = PROJECT_ROOT / "data" / "config.json"
DEFAULT_WATCH_DIR = PROJECT_ROOT / "gelen_fotograflar"
APPROVED_DIR = PROJECT_ROOT / "onaylanan_paylasimlar"

st.set_page_config(
    page_title="İki Ajanlı Otonom Kuş Tanıma ve Instagram Ajanı",
    page_icon="🐦",
    layout="wide",
)

st.markdown(
    """
    <style>
    .ig-hashtags {
        color: #00376b;
        font-size: 0.92rem;
        line-height: 1.5;
        margin-top: 6px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)



def get_local_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def pick_folder_via_explorer(initial_dir: str) -> str:
    script = (
        "import tkinter as tk; from tkinter import filedialog; "
        "root = tk.Tk(); root.withdraw(); root.attributes('-topmost', True); "
        f"path = filedialog.askdirectory(initialdir={initial_dir!r}, title='Kuş Fotoğrafları Klasörünü Seçin'); "
        "print(path or '')"
    )
    try:
        return subprocess.check_output([sys.executable, "-c", script], text=True, timeout=120).strip()
    except Exception:
        return ""


def pick_file_via_explorer(initial_dir: str) -> str:
    script = (
        "import tkinter as tk; from tkinter import filedialog; "
        "root = tk.Tk(); root.withdraw(); root.attributes('-topmost', True); "
        "ft = [('Görsel Dosyaları', '*.jpg *.jpeg *.png *.webp'), ('Tüm Dosyalar', '*.*')]; "
        f"path = filedialog.askopenfilename(initialdir={initial_dir!r}, title='Kuş Fotoğrafı Seçin', filetypes=ft); "
        "print(path or '')"
    )
    try:
        return subprocess.check_output([sys.executable, "-c", script], text=True, timeout=120).strip()
    except Exception:
        return ""


st.title("İki Ajanlı Otonom Kuş Tanıma ve Instagram Paylaşım Sistemi")
st.caption(
    "Akdeniz Üniversitesi · Veri Analitiği Yüksek Lisans Final Ödevi · "
    "Otomatik Klasör İzleme → 1. Ajan (BioCLIP 1 + GBIF/Wiki) → 2. Ajan (Denetleyici) → Instagram Önizleme ve Onay"
)

if "watch_folder" not in st.session_state:
    st.session_state["watch_folder"] = str(load_saved_watch_folder(CONFIG_PATH, DEFAULT_WATCH_DIR))
if "manual_explorer_file" not in st.session_state:
    st.session_state["manual_explorer_file"] = ""
if "last_processed_key" not in st.session_state:
    # Uygulama ilk acildiginda klasordeki mevcut son fotografi baz al; yeni fotograf atilinca otomatik tetiklensin
    init_latest = get_latest_photo(Path(st.session_state["watch_folder"]))
    st.session_state["last_processed_key"] = (
        f"{init_latest.path}|{init_latest.modified_timestamp}" if init_latest else ""
    )
if "auto_trigger_photo" not in st.session_state:
    st.session_state["auto_trigger_photo"] = None

# --- SOL PANEL ---
with st.sidebar:
    st.header(
        "1. Fotoğraf Klasörü (Dosya Gezgini)",
        help="Lütfen fotoğraf yükleyeceğiniz klasörü önceden seçiniz. Seçtiğiniz bu klasöre Windows Dosya Gezgini'nden yeni bir kuş fotoğrafı kopyaladığınızda ajan bunu otomatik algılayıp analiz eder.",
    )
    if st.button(
        "📂 Dosya Gezgini'nden Klasör Seç",
        type="primary",
        use_container_width=True,
        help="Lütfen fotoğraf yükleyeceğiniz klasörü önceden seçiniz. Program bu klasörü izler ve içine attığınız en son kuş fotoğrafını otomatik analiz eder.",
    ):
        chosen = pick_folder_via_explorer(st.session_state["watch_folder"])
        if chosen:
            st.session_state["watch_folder"] = chosen
            st.session_state["manual_explorer_file"] = ""
            save_watch_folder(CONFIG_PATH, Path(chosen))
            cur_latest = get_latest_photo(Path(chosen))
            st.session_state["last_processed_key"] = (
                f"{cur_latest.path}|{cur_latest.modified_timestamp}" if cur_latest else ""
            )
            st.success(f"Klasör seçildi: {chosen}")
            st.rerun()
        else:
            st.info("Klasör seçimi iptal edildi veya masaüstü penceresi açılamadı.")

    if st.button("🖼️ Dosya Gezgini'nden Tek Fotoğraf Seç", use_container_width=True):
        chosen_file = pick_file_via_explorer(st.session_state["watch_folder"])
        if chosen_file:
            st.session_state["manual_explorer_file"] = chosen_file
            st.success(f"Fotoğraf seçildi: {Path(chosen_file).name}")
            st.rerun()

    folder_input = st.text_input(
        "Seçili Klasör Yolu",
        value=st.session_state["watch_folder"],
        help="Lütfen fotoğraf yükleyeceğiniz klasörü önceden seçiniz. Yukarıdaki butonla Windows Dosya Gezgini'nden seçebilir veya klasör yolunu buraya doğrudan yapıştırabilirsiniz.",
    )
    if folder_input.strip() != st.session_state["watch_folder"]:
        target_p = Path(folder_input.strip())
        target_p.mkdir(parents=True, exist_ok=True)
        st.session_state["watch_folder"] = str(target_p)
        save_watch_folder(CONFIG_PATH, target_p)
        cur_latest = get_latest_photo(target_p)
        st.session_state["last_processed_key"] = (
            f"{cur_latest.path}|{cur_latest.modified_timestamp}" if cur_latest else ""
        )

    watch_folder = Path(st.session_state["watch_folder"])

    auto_watch = st.toggle(
        "🔄 Klasörü Otomatik İzle (Yeni fotoğraf gelince kendiliğinden analiz et)",
        value=True,
        help="Açıkken 3 saniyede bir seçili klasörü kontrol eder; Dosya Gezgini'nden yeni fotoğraf attığınız anda otomatik analiz başlatır.",
    )

    st.divider()
    st.header("2. 📱 Telefondan Kullanım (Aynı Wi-Fi)")
    lan_ip = get_local_lan_ip()
    st.code(f"http://{lan_ip}:8501", language="text")
    st.caption(
        "Aynı Wi-Fi'deki telefon tarayıcısından açıp 'Ana Ekrana Ekle' diyerek uygulama gibi kullanabilirsiniz."
    )

    st.divider()
    st.header("3. Hız ve Yerel Ajan Ayarları")
    speed_mode = st.radio(
        "Çalışma Modu",
        options=[
            "⚡ Hızlı Mod (~3 saniye — önerilen)",
            "🧠 Yerel Ollama Modu (~15-30 saniye)",
        ],
        index=0,
        help=(
            "Hızlı Mod: BioCLIP 1 (yerel) + GBIF/Wikipedia + 1. Ajan (kaynak-tabanlı) + 2. Ajan (bağımsız denetçi) "
            "ile toplam ~3 saniyede biter. Yerel Ollama Modu: metni ayrıca gemma4:e4b ile zenginleştirir (hızlı think=False ayarıyla)."
        ),
    )
    use_ollama = speed_mode.startswith("🧠")
    use_ollama_reviewer = False
    action_override = "general"
    if use_ollama:
        ollama_model = st.text_input("Ollama Model Adı", value="gemma4:e4b")
        use_ollama_reviewer = st.checkbox(
            "2. Ajan da Ollama LLM kullansın (ek ~10-15 sn)",
            value=False,
            help="Kapalıyken 2. Ajan 100 puanlık bağımsız bilimsel kaynak ve kural denetimini anında (<0.01 sn) yapar.",
        )
    else:
        ollama_model = "gemma4:e4b"
    min_editor_score = st.slider("2. Ajan Onay Eşiği (Puan)", 70, 95, 85, 5)

    st.divider()
    st.header("4. Instagram Graph API (Direkt Paylaşım)")
    st.caption(
        "Tamamen ücretsizdir; doldurulması zorunlu değildir. Boş bırakırsanız onayladığınız gönderi yerel klasöre hazır paket olarak kaydedilir."
    )
    ig_user_id = st.text_input(
        "IG_USER_ID (Instagram Hesap Kimliği)",
        value="",
        type="password",
        help=(
            "Instagram İşletme veya İçerik Üretici hesabınızın 17 haneli sayısal kimliğidir "
            "(ör. 17841400123456789). Kullanıcı adı veya profil linki değildir. "
            "Ücretsiz olarak developers.facebook.com -> Graph API Explorer üzerinden alınır."
        ),
    )
    ig_access_token = st.text_input(
        "IG_ACCESS_TOKEN (Erişim Jetonu)",
        value="",
        type="password",
        help=(
            "Şifrenizi paylaşmadan bu uygulamanın hesabınıza gönderi atmasına izin veren "
            "ücretsiz dijital anahtardır. developers.facebook.com -> Graph API Explorer "
            "ekranında 'instagram_basic' ve 'instagram_content_publish' izinlerini seçip "
            "'Generate Access Token' diyerek ücretsiz oluşturabilirsiniz."
        ),
    )
    ig_public_url = st.text_input(
        "Kamusal HTTPS Görsel URL (opsiyonel)",
        value="",
        help=(
            "Meta Instagram API güvenlik nedeniyle bilgisayardaki yerel dosyayı (C:\\...) doğrudan "
            "kabul etmez; fotoğrafın https:// ile başlayan herkese açık bir bağlantıda (ör. kendi "
            "sunucunuz veya geçici görsel barındırma linki) bulunmasını ister. Boş bırakırsanız "
            "paylaşıma hazır JPEG yerel klasöre kaydedilir."
        ),
    )
    with st.expander("❓ Bu bilgiler nedir? Ücretsiz nasıl alınır?"):
        st.markdown(
            """**1. Ücretli mi?** Hayır, tamamen **ücretsizdir**.

**2. Neden sadece Instagram linki yetmiyor?** Profil linki herkese açıktır; Instagram güvenlik gereği yalnızca resmî izin anahtarı (Token) ile dış programların paylaşım yapmasına izin verir. Şifreyle bot girişi hesabı kilitleyebilir.

**3. Nasıl alınır? (3 Adım):**
- Instagram uygulamasından hesabınızı ücretsiz olarak **İçerik Üretici / İşletme** hesabına çevirin.
- [developers.facebook.com](https://developers.facebook.com/) adresinden ücretsiz bir Meta uygulaması açın.
- **Graph API Explorer** aracından `IG_USER_ID` ve `IG_ACCESS_TOKEN` değerlerini kopyalayıp yukarı yapıştırın."""
        )

    st.divider()
    st.subheader("Dayanıklılık Testi")
    sim_offline = st.checkbox("İnternet kesintisini simüle et", value=False)
    sim_api_err = st.checkbox("Kaynak API hatasını simüle et", value=False)


@st.cache_resource(show_spinner="BioCLIP 1 modeli hazırlanıyor (ilk açılışta ~599 MB indirilir)...")
def get_agent(model_name: str, editor_threshold: int) -> BirdAgent:
    agent = BirdAgent(
        project_root=PROJECT_ROOT,
        device="cpu",
        ollama_model=model_name,
        min_editor_score=editor_threshold,
    )
    agent.recognizer.load()
    return agent


# --- OTOMATIK KLASOR IZLEYICI (3 SANIYEDE BIR KONTROL) ---
@st.fragment(run_every=3 if auto_watch else None)
def folder_watcher_heartbeat() -> None:
    if not auto_watch:
        return
    latest_now = get_latest_photo(watch_folder)
    if latest_now is None:
        st.caption(f"🟢 Otomatik izleme aktif: `{watch_folder}` klasörüne yeni fotoğraf bekleniyor...")
        return

    current_key = f"{latest_now.path}|{latest_now.modified_timestamp}"
    if current_key != st.session_state.get("last_processed_key", ""):
        st.session_state["last_processed_key"] = current_key
        st.session_state["manual_explorer_file"] = ""
        st.session_state["auto_trigger_photo"] = latest_now
        st.rerun()
    else:
        st.caption(
            f"🟢 Otomatik izleme aktif (`{watch_folder}`): Dosya Gezgini'nden yeni kuş fotoğrafı kopyaladığınızda otomatik analiz başlar."
        )


folder_watcher_heartbeat()

# --- ANA EKRAN: SECILI FOTOGRAF ---
st.subheader("Analiz Edilecek Kuş Fotoğrafı")
photos_in_folder = list_folder_photos(watch_folder)
latest_photo = get_latest_photo(watch_folder)

col_left, col_right = st.columns([1.1, 1.3])
selected_image = None
selected_photo_meta = None

with col_right:
    st.markdown(
        "**Otomatik Çalışma Akışı:**\n"
        "1. Sol panelden **📂 Dosya Gezgini'nden Klasör Seç** ile klasörünüzü seçin.\n"
        "2. O klasöre Windows Dosya Gezgini'nden yeni bir kuş fotoğrafı attığınızda **program otomatik tetiklenir**.\n"
        "3. **1. Ajan** türü tanır, GBIF/Wikipedia ile doğrular ve TR/EN içerik üretir.\n"
        "4. **2. Ajan** içeriği denetler; onaylanan içerik **Instagram gönderi önizlemesi** olarak onayınıza sunulur."
    )
    quick_upload = st.file_uploader(
        "📱 Telefon / Galeri veya Hızlı Fotoğraf Ekle (tanımlı klasöre kaydeder ve otomatik analiz eder)",
        type=["jpg", "jpeg", "png", "webp"],
    )
    if quick_upload is not None:
        upload_sig = f"{quick_upload.name}|{quick_upload.size}"
        if upload_sig != st.session_state.get("last_uploaded_file_sig"):
            st.session_state["last_uploaded_file_sig"] = upload_sig
            watch_folder.mkdir(parents=True, exist_ok=True)
            dest = watch_folder / quick_upload.name
            dest.write_bytes(quick_upload.getvalue())
            st.session_state["manual_explorer_file"] = ""
            latest_photo = get_latest_photo(watch_folder)
            if latest_photo:
                new_key = f"{latest_photo.path}|{latest_photo.modified_timestamp}"
                st.session_state["last_processed_key"] = new_key
                st.session_state["auto_trigger_photo"] = latest_photo
                st.rerun()

    if photos_in_folder:
        with st.expander(f"Klasördeki fotoğraflar ({len(photos_in_folder)} adet — en yeniden eskiye)"):
            st.table(
                [
                    {"Dosya": p.filename, "Yüklenme Zamanı": p.modified_iso, "Boyut (KB)": p.size_kb}
                    for p in photos_in_folder[:10]
                ]
            )

with col_left:
    manual_path_str = st.session_state.get("manual_explorer_file", "")
    if manual_path_str and Path(manual_path_str).exists():
        mp = Path(manual_path_str)
        st.success(f"**Dosya Gezgini'nden seçilen fotoğraf:** `{mp.name}`")
        selected_image = Image.open(mp).convert("RGB")
        selected_photo_meta = PhotoCandidate(
            path=str(mp),
            filename=mp.name,
            modified_timestamp=mp.stat().st_mtime,
            modified_iso="Dosya Gezgini seçimi",
            size_kb=round(mp.stat().st_size / 1024.0, 1),
        )
        st.image(selected_image, caption=str(mp), use_container_width=True)
    elif latest_photo:
        st.success(
            f"**Klasördeki en son fotoğraf:** `{latest_photo.filename}` "
            f"({latest_photo.modified_iso} · {latest_photo.size_kb} KB)"
        )
        selected_image = Image.open(latest_photo.path).convert("RGB")
        selected_photo_meta = latest_photo
        st.image(selected_image, caption=f"Klasör: {watch_folder}", use_container_width=True)
    else:
        st.warning(
            f"Tanımlı klasörde (`{watch_folder}`) henüz fotoğraf yok. "
            "Klasöre Dosya Gezgini'nden bir kuş fotoğrafı kopyaladığınızda otomatik analiz başlayacaktır."
        )

with col_right:
    run_btn = st.button(
        "🚀 Şimdi Manuel Analiz Et (1. Ajan → 2. Ajan)",
        type="primary",
        use_container_width=True,
        disabled=(selected_image is None),
    )

# --- OTOMATIK VEYA MANUEL AJAN TETIKLEME ---
auto_photo = st.session_state.pop("auto_trigger_photo", None)
should_run = False
trigger_reason = ""

if auto_photo is not None and Path(auto_photo.path).exists():
    selected_image = Image.open(auto_photo.path).convert("RGB")
    selected_photo_meta = auto_photo
    should_run = True
    trigger_reason = f"Yeni fotoğraf algılandı ({auto_photo.filename}) — otomatik analiz başlatıldı!"
elif run_btn and selected_image is not None:
    should_run = True
    trigger_reason = "Manuel analiz başlatıldı..."

if should_run and selected_image is not None:
    agent = get_agent(ollama_model, min_editor_score)
    status_box = st.status(trigger_reason, expanded=True)

    result = agent.run(
        image=selected_image,
        source_photo=selected_photo_meta,
        use_ollama=use_ollama,
        use_ollama_reviewer=use_ollama_reviewer,
        unload_vision_before_llm=False,
        simulate_offline=sim_offline,
        simulate_api_error=sim_api_err,
        action_override=action_override,
        progress_cb=lambda m: status_box.write(m),
    )
    status_box.update(
        label=f"Ajan akışı tamamlandı — Durum: {result.status} ({result.total_seconds:.2f} sn)",
        state="complete" if result.status == "AWAITING_USER_APPROVAL" else "error",
    )
    st.session_state["last_result"] = result
    st.session_state["last_image"] = selected_image
    st.session_state["publish_outcome"] = None

# --- SONUCLAR, INSTAGRAM ONIZLEME KARTI VE KULLANICI ONAYI ---
if "last_result" in st.session_state and st.session_state["last_result"] is not None:
    result = st.session_state["last_result"]
    img_for_post = st.session_state["last_image"]

    # --- GORSEL AJAN KARAR AKISI (5 ASAMA) ---
    if result.pipeline_steps:
        st.subheader("Ajan Karar Akışı")
        step_cols = st.columns(len(result.pipeline_steps))
        icon_map = {"ok": "✅", "warn": "⚠️", "fail": "❌", "skip": "⏭️"}
        for col, stp in zip(step_cols, result.pipeline_steps):
            ic = icon_map.get(stp["status"], "•")
            with col:
                with st.container(border=True):
                    st.markdown(f"**{ic} {stp['stage']}**")
                    st.caption(stp["detail"])

    if result.human_correction_applied:
        hc = result.human_correction_applied
        st.info(
            f"🧠 **Hafızadan İnsan Düzeltmesi Uygulandı:** Bu fotoğraf için daha önce kaydettiğiniz "
            f"**{hc['corrected_turkish']} ({hc['corrected_scientific']})** türü kullanıldı."
        )
    elif result.duplicate_previous_run:
        pr = result.duplicate_previous_run
        st.info(
            f"🧠 **Hafıza Uyarısı (Tekrar Fotoğraf):** Bu fotoğraf daha önce **{pr['created_at']}** tarihinde "
            f"işlenmiş (Önceki durum: `{pr['status']}`)."
        )

    if result.decision:
        for w in result.decision.warnings:
            st.warning(w)

    if result.vision and result.decision:
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Toplam Süre", f"{result.total_seconds:.2f} sn")
        m2.metric("Görsel Analiz", f"{result.vision.inference_seconds:.2f} sn")
        m3.metric("Kuş Kapısı (Aves)", f"%{result.vision.aves_probability * 100:.1f}")
        m4.metric("2. Ajan Puanı", f"{result.review.total_score}/100" if result.review else "—")

    if result.status not in ("AWAITING_USER_APPROVAL", "HUMAN_REVIEW_REQUIRED"):
        reason = result.decision.reason if result.decision else "Fotoğraf bulunamadı."
        st.error(f"**Ajan İşlemi Güvenle Durdurdu ({result.status}):** {reason}")
    else:
        res = result.decision.research
        cnt = result.content
        rev = result.review
        assert res is not None and cnt is not None and rev is not None

        st.divider()
        st.subheader("Instagram Gönderi Önizlemesi ve Kullanıcı Onayı")

        ig_col, ctrl_col = st.columns([1.05, 1.15])

        with ig_col:
            ig_jpeg_bytes = prepare_instagram_jpeg(img_for_post)
            ig_preview_img = Image.open(io.BytesIO(ig_jpeg_bytes))
            with st.container(border=True):
                st.markdown("**📷 doga_gozlem_ajani** · *Türkiye*")
                st.image(ig_preview_img, use_container_width=True)
                st.markdown("❤️ &nbsp;&nbsp; 💬 &nbsp;&nbsp; ✈️ &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp; 🔖")
                st.markdown(f"**{cnt.title_tr}**")
                st.write(cnt.caption_tr)
                st.markdown(
                    f'<div class="ig-hashtags">{" ".join(cnt.hashtags)}</div>',
                    unsafe_allow_html=True,
                )

        with ctrl_col:
            if rev.approved:
                st.success(
                    f"**2. Ajan (Denetleyici) Onayı:** GEÇTİ ({rev.total_score}/100 · Tur {rev.revision_round})"
                )
            else:
                st.warning(
                    f"**2. Ajan (Denetleyici):** İnsan incelemesi öneriliyor ({rev.total_score}/100)."
                )

            st.markdown("**1. Ajan ↔ 2. Ajan İletişim Günlüğü**")
            for line in result.agent_dialogue:
                st.write(f"- {line}")

            st.markdown("**Doğrulanmış Kaynaklar**")
            for src in res.sources:
                st.markdown(f"- [{src['name']}]({src['url']})")

            st.divider()
            st.markdown("### Paylaşım Onayı")
            b1, b2 = st.columns(2)
            if not rev.approved:
                st.error(
                    "🔒 **Paylaşım Kilitli:** 2. Ajan (Denetleyici) bu taslağı onaylamadığı için "
                    "Instagram paylaşımı engellendi. Lütfen fotoğrafı veya ayarları güncelleyip tekrar deneyin."
                )
            with b1:
                if st.button(
                    "✅ Onaylıyorum — Instagram'da Paylaş",
                    type="primary",
                    use_container_width=True,
                    disabled=(not rev.approved),
                ):
                    publisher = InstagramPublisher(APPROVED_DIR)
                    pub_res = publisher.publish_after_approval(
                        image=img_for_post,
                        content=cnt,
                        research=res,
                        full_report=result.to_dict(),
                        ig_user_id=ig_user_id,
                        ig_access_token=ig_access_token,
                        public_image_url=ig_public_url,
                    )
                    st.session_state["publish_outcome"] = pub_res
            with b2:
                if st.button("❌ İptal Et / Paylaşma", use_container_width=True):
                    st.session_state["publish_outcome"] = "CANCELLED"

            outcome = st.session_state.get("publish_outcome")
            if outcome == "CANCELLED":
                st.info("Paylaşım kullanıcı tarafından iptal edildi.")
            elif outcome is not None:
                if outcome.success:
                    st.success(outcome.message)
                elif outcome.mode == "LOCAL_APPROVED_PACKAGE":
                    st.info(outcome.message)
                else:
                    st.error(outcome.message)

            zip_bytes = create_ready_to_post_zip(img_for_post, cnt, res, result.to_dict())
            st.download_button(
                label="📦 Paylaşıma Hazır Instagram Paketini (.zip) İndir",
                data=zip_bytes,
                file_name=f"{res.canonical_name.lower().replace(' ', '_')}_instagram.zip",
                mime="application/zip",
                use_container_width=True,
            )

        with st.expander("İlk 5 Aday Tür Tahmini ve Adım İzleme Günlüğü"):
            st.table(
                [
                    {
                        "Sıra": i + 1,
                        "Bilimsel Ad": c.scientific_name,
                        "İngilizce Ad": c.english_name,
                        "Olasılık": f"%{c.probability * 100:.1f}",
                        "Kosinüs": f"{c.cosine_similarity:.3f}",
                    }
                    for i, c in enumerate(result.vision.top_candidates)
                ]
            )
            for tline in result.step_trace:
                st.write(f"- {tline}")


# --- INSAN GERI BILDIRIMI (TUR DUZELTME) ---
if "last_result" in st.session_state and st.session_state["last_result"] is not None:
    _res_fb = st.session_state["last_result"]
    if _res_fb.image_hash:
        with st.expander("✏️ Yanlış tür tahmini mi? Doğru türü bildir (Hafızaya Kaydet)"):
            st.caption(
                "Ajan yanlış tür tahmin ettiyse doğru türü aşağıdan kaydedebilirsiniz. "
                "Bu düzeltme SQLite hafızasına kaydedilir ve aynı fotoğraf tekrar işlendiğinde otomatik uygulanır."
            )
            c_fb1, c_fb2, c_fb3 = st.columns([1.2, 1.2, 1.4])
            with c_fb1:
                corr_tr_in = st.text_input("Doğru Türkçe Ad", placeholder="ör. Dağ kuyruksallayanı")
            with c_fb2:
                corr_sci_in = st.text_input("Doğru Bilimsel Ad (Latince)", placeholder="ör. Motacilla cinerea")
            with c_fb3:
                corr_note_in = st.text_input("Kısa Not (opsiyonel)", placeholder="ör. Sarı karınlı birey")
            if st.button("💾 Düzeltmeyi Ajan Hafızasına Kaydet"):
                if corr_tr_in.strip() and corr_sci_in.strip():
                    _ag = get_agent(ollama_model, min_editor_score)
                    orig_sci = (
                        _res_fb.decision.research.canonical_name
                        if (_res_fb.decision and _res_fb.decision.research)
                        else (
                            _res_fb.vision.top_candidates[0].scientific_name
                            if (_res_fb.vision and _res_fb.vision.top_candidates)
                            else ""
                        )
                    )
                    _ag.memory.save_human_correction(
                        image_hash=_res_fb.image_hash,
                        original_scientific=orig_sci,
                        corrected_scientific=corr_sci_in.strip(),
                        corrected_turkish=corr_tr_in.strip(),
                        note=corr_note_in.strip(),
                    )
                    st.success(
                        f"Kaydedildi! Bu fotoğraf ({_res_fb.image_hash}) için artık "
                        f"**{corr_tr_in.strip()} ({corr_sci_in.strip()})** referans alınacak."
                    )
                else:
                    st.warning("Lütfen hem Türkçe adı hem bilimsel adı girin.")

# --- AJAN HAFIZASI (SQLITE) VE TEK vs CIFT AJAN DENEY SONUCLARI ---
st.divider()
tab_mem, tab_ablation = st.tabs(["🧠 Ajan Hafızası (SQLite Geçmişi)", "📊 Tek Ajan vs. Çift Ajan Deneyi"])

with tab_mem:
    _mem_agent = get_agent(ollama_model, min_editor_score)
    stats = _mem_agent.memory.get_summary_stats()
    sm1, sm2, sm3, sm4 = st.columns(4)
    sm1.metric("Toplam Analiz", stats["total_runs"])
    sm2.metric("Onaylanan Gönderi", stats["approved_runs"])
    sm3.metric("Reddedilen / Durdurulan", stats["rejected_or_stopped"])
    sm4.metric("İnsan Düzeltmesi", stats["human_corrections"])

    recent = _mem_agent.memory.list_recent_history(limit=15)
    if recent:
        st.markdown("**Son Analizler**")
        st.table(
            [
                {
                    "Tarih": r["created_at"],
                    "Dosya": r["filename"],
                    "Durum": r["status"],
                    "Tür": f"{r['predicted_turkish'] or '—'} ({r['predicted_scientific'] or '—'})",
                    "2. Ajan": f"{r['reviewer_score']}/100" if r["reviewer_score"] else "—",
                    "Parmak İzi": r["image_hash"],
                }
                for r in recent
            ]
        )
    else:
        st.caption("Henüz kaydedilmiş analiz geçmişi yok.")

    corrs = _mem_agent.memory.list_human_corrections(limit=15)
    if corrs:
        st.markdown("**Kayıtlı İnsan Geri Bildirimleri (Tür Düzeltmeleri)**")
        st.table(
            [
                {
                    "Tarih": c["updated_at"],
                    "Parmak İzi": c["image_hash"],
                    "Eski Tahmin": c["original_scientific"] or "—",
                    "Doğru Tür": f"{c['corrected_turkish']} ({c['corrected_scientific']})",
                    "Not": c["note"] or "—",
                }
                for c in corrs
            ]
        )

with tab_ablation:
    ablation_file = PROJECT_ROOT / "tests" / "ablation_results.json"
    if ablation_file.exists():
        ab = json.loads(ablation_file.read_text(encoding="utf-8"))
        sa = ab["single_agent"]
        da = ab["dual_agent"]
        st.caption(
            f"12 kontrollü test senaryosu üzerinde ölçülen gerçek deney sonuçları "
            f"(Hızlı Mod kural tabanlı 2. Ajan denetimi + geri bildirim döngüsü; Gemma 4 isteğe bağlıdır)."
        )
        st.table(
            [
                {
                    "Ölçülen Kriter": "Hatalı içerik sayısı",
                    "Tek Ajan (Denetimsiz)": sa["hatali_icerik_sayisi"],
                    "Çift Ajan (Geri Bildirimli)": da["hatali_icerik_sayisi"],
                },
                {
                    "Ölçülen Kriter": "Kaynaksız bilgi sayısı",
                    "Tek Ajan (Denetimsiz)": sa["kaynaksiz_bilgi_sayisi"],
                    "Çift Ajan (Geri Bildirimli)": da["kaynaksiz_bilgi_sayisi"],
                },
                {
                    "Ölçülen Kriter": "Yanlış paylaşım kararı",
                    "Tek Ajan (Denetimsiz)": sa["yanlis_paylasim_karari"],
                    "Çift Ajan (Geri Bildirimli)": da["yanlis_paylasim_karari"],
                },
                {
                    "Ölçülen Kriter": "Geri bildirimle düzeltilen taslak",
                    "Tek Ajan (Denetimsiz)": sa["geri_bildirimle_duzeltilen"],
                    "Çift Ajan (Geri Bildirimli)": da["geri_bildirimle_duzeltilen"],
                },
                {
                    "Ölçülen Kriter": "Ortalama denetim süresi (ms)",
                    "Tek Ajan (Denetimsiz)": sa["ortalama_denetim_suresi_ms"],
                    "Çift Ajan (Geri Bildirimli)": da["ortalama_denetim_suresi_ms"],
                },
            ]
        )
    else:
        st.info("Deney sonuçlarını üretmek için `python tests/ablation_single_vs_dual.py` komutunu çalıştırın.")
