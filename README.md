# İki Ajanlı Otonom Kuş Tanıma, Klasör İzleme ve Instagram Paylaşım Sistemi

- **Öğrenci:** Zafer Özkan (202552099015)
- **Üniversite / Program:** Akdeniz Üniversitesi — Veri Analitiği Yüksek Lisans
- **Ders / Çalışma:** Yapay Zekâ Ajanı Geliştirme Final Ödevi

## Sistem Nasıl Çalışır?
1. **Klasör Tanımlama:** Kullanıcı arayüzde bir fotoğraf klasörü tanımlar (varsayılan: `gelen_fotograflar/`).
2. **En Son Fotoğrafı Otomatik Seçme:** Program çalıştırıldığında tanımlı klasöre **en son yüklenen** kuş fotoğrafını (`mtime`) otomatik olarak bulur. Kullanıcı hiçbir kuş adı veya bilgi girmez.
3. **1. Ajan (Üretici Ajan):** Yerel **BioCLIP 1** (599 MB, MIT) ile fotoğrafın kuş olup olmadığını (**Taksonomi Kapısı**) ve Türkiye'deki **400 kuş türü** içindeki en olası 5 adayı belirler; **GBIF**, **Wikidata**, **Wikipedia (TR/EN)** ve **iNaturalist** ile doğrular; yerel **Ollama (`gemma4:e4b`, yalnızca metin modu)** veya kaynak tabanlı yedek motorla TR/EN Instagram içeriği üretir.
4. **2. Ajan (Bağımsız Denetleyici Ajan):** 1. Ajan'ın ürettiği içeriği bilimsel ad korunumu, kaynak dışı ölçü/bilgi kontrolü, iki dilli tutarlılık ve Instagram sınırları açısından denetler; eksik bulursa düzeltme geri bildirimiyle 1. Ajan'a geri gönderir (en fazla 3 tur).
5. **Instagram Gönderi Önizlemesi ve Onay:** 2. Ajan onayladığında içerik gerçekçi bir **Instagram gönderi önizleme kartı** olarak kullanıcıya sunulur ve onay istenir.
6. **Onay Sonrası Paylaşım:** Kullanıcı *"Onaylıyorum — Instagram'da Paylaş"* dediğinde:
   - Resmî Meta Instagram Graph API bilgileri (`IG_USER_ID`, `IG_ACCESS_TOKEN`, kamusal HTTPS görsel URL'si) giriliyse gerçek Meta Graph API üzerinden yayınlanır.
   - Bu bilgiler girilmediyse gerçek paylaşım yapılmış gibi **gösterilmez**; onaylanan Instagram görseli (JPEG, 4:5–1,91:1) ve metni `onaylanan_paylasimlar/` klasörüne kaydedilir ve `.zip` olarak indirilebilir.

## Kurulum ve Çalıştırma (Windows 64-bit, Python 3.10–3.14)
1. ZIP dosyasını bir klasöre çıkarın.
2. `KURULUM.bat` dosyasına çift tıklayın (yalnızca bir kez).
3. `BASLAT.bat` dosyasına çift tıklayın; Türkçe arayüz tarayıcınızda açılır.
4. Sol panelden izlenecek klasörü tanımlayın, içine bir kuş fotoğrafı kopyalayın ve **"En Son Fotoğrafı Analiz Et"** düğmesine basın.

## Gizlilik ve Maliyet
- **Tamamen ücretsiz ve yereldir:** Ücretli API, kredi kartı veya abonelik gerekmez.
- **Gizli bilgi içermez:** ZIP dosyasında hiçbir API anahtarı, şifre veya kişisel hesap bilgisi bulunmaz.
