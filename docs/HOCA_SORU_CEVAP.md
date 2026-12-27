# Hoca Sunum Savunması: Olası Sorular ve Sade Akademik Cevaplar

**Öğrenci:** Zafer Özkan (202552099015) · **Akdeniz Üniversitesi — Veri Analitiği Yüksek Lisans**

Bu rehber, sunum sırasında hocanızın sorabileceği temel kavramsal ve teknik sorulara kısa, net ve akademik olarak doğru yanıtlar verebilmeniz için hazırlanmıştır.

### 1. Projenin amacı nedir ve hangi problemi çözüyoruz?
Doğa fotoğrafçılarının çektiği kuş fotoğraflarında tür tanımlama, güvenilir biyolojik kaynaklardan bilgi toplama ve iki dilli sosyal medya içeriği hazırlama süreci zaman alıcı ve hataya açıktır. Bu proje, kullanıcıdan hiçbir kuş adı veya bilgi istemeden yalnızca fotoğraf girdisiyle bu süreci uçtan uca ve yerel olarak otomatikleştiren bir yapay zekâ ajanı geliştirmeyi amaçlar.

### 2. Neden bu proje sıradan bir yapay zekâ uygulaması değil, bir yapay zekâ ajanıdır?
Sıradan bir yapay zekâ uygulaması fotoğrafı tek bir modele gönderir ve dönen cevabı sorgulamadan ekrana basar. Bir **yapay zekâ ajanı** ise belirli bir hedef doğrultusunda birden fazla adımı planlar, harici araçlar kullanır (GBIF, Wikidata, Wikipedia), kendi çıktısını ölçütlere göre değerlendirir, belirsizlik durumunda alternatif adaylara geçer ve kanıt yetersizse işlemi durdurur.

### 3. Yapay zekâ modeli ile yapay zekâ ajanı arasındaki fark nedir?
Model, yalnızca girdi alıp tahmin üreten tek bir bileşendir (örneğin BioCLIP veya Gemma 4). Ajan ise bu modelleri, harici API araçlarını, bellek yönetimini, doğrulama kurallarını ve karar mekanizmasını bir amaç etrafında otonom biçimde yöneten üst sistemdir.

### 4. Görsel sınıflandırma nedir ve neden sıfır-atış (zero-shot) BioCLIP seçtik?
Görsel sınıflandırma, bir fotoğrafı belirli kategorilerden birine atama işlemidir. Klasik kapalı-küme modeller (ör. 525 sınıflı EfficientNet) yalnızca eğitimde gördüğü sabit sınıfları bilebilir; Türkiye kuşu listede yoksa yanlış bir Kuzey Amerika kuşunu zorla seçer. Biyolojiye özel 10 milyon organizma görseliyle eğitilmiş **BioCLIP 1** ise görüntüyü ve tür adlarını ortak bir vektör uzayında karşılaştırır; böylece Türkiye'de gözlemlenen 400 kuş türünü sıfır-atış (yeniden eğitim gerekmeden) sınıflandırabilir.

### 5. Bir model neden yanlış tür tahmin edebilir?
Başlıca dört nedeni vardır: (1) Türün modelin eğitim veya aday listesinde yer almaması, (2) fotoğrafın bulanık, karanlık veya kuşun çok uzakta olması, (3) aynı karede birden fazla tür bulunması, (4) birbirine çok benzeyen yakın akrabalar (ör. Kerkenez ve Küçük kerkenez) veya dişi/genç bireylerin farklı tüy desenlerine sahip olması.

### 6. Halüsinasyon nedir ve projemizde nasıl ortaya çıktı?
Halüsinasyon, bir yapay zekâ modelinin gerçekte var olmayan bilgiyi varmış gibi kendinden emin biçimde uydurmasıdır. Önceki deneylerimizde Gemma 4 E4B, Ak kuyruksallayan (*Motacilla alba*) için gerçekte var olmayan *"Avis alba-cauda"* bilimsel adını ve 50–65 cm gibi tamamen yanlış bir boy ölçüsü uydurmuştur.

### 7. Kaynak bilgisine dayandırma (grounding) nedir ve neden harici kaynak kullanıyoruz?
Kaynak bilgisine dayandırma, dil modelinin kendi ezberine güvenmek yerine yalnızca dışarıdan doğrulanmış metinleri kullanarak içerik üretmesidir. Dil modellerinin hafızası özellikle Türkçe ornitoloji terimlerinde zayıftır; bu yüzden GBIF, Wikidata ve Wikipedia'dan canlı veri çekip içeriği yalnızca bu verilere dayandırıyoruz.

### 8. Bir türün GBIF'te bulunması fotoğrafın doğru tanındığını kanıtlar mı?
**Hayır, kesinlikle kanıtlamaz.** Bu ayrım projemizin en önemli akademik noktalarından biridir. Örneğin *Perisoreus infaustus* (Sibirya alakargası) GBIF'te geçerli bir bilimsel addır, ancak fotoğraftaki kuş Ak kuyruksallayan iken bu adı doğrulamak görsel hatayı düzeltmez. Bu nedenle sistemimizde **taksonomik geçerlilik** (GBIF `/species/match`), **bölgesel bulunabilirlik** (`country=TR`) ve **görsel benzerlik eşiği** (`kosinüs >= 0,27` ve `Aves kapısı >= 0,50`) üç ayrı kontrol olarak uygulanır.

### 9. Ajan kararlarını nasıl veriyor ve yanlış sonuç ürettiğinde ne yapıyor?
Önce Taksonomi Kapısı fotoğrafın kuş olup olmadığını denetler (`Aves < 0,50` ise reddeder). Ardından ham kosinüs benzerliği `< 0,27` ise türün kapsam dışı olabileceğini anlayıp durdurur (örneğin Kuzey kardinali testinde softmax %90 olmasına rağmen kosinüs 0,243 çıktığı için ajan yanılmayıp durdurmuştur). Yeterli kanıt yoksa veya internet/API kesilirse en fazla 3 aday değerlendirdikten sonra sonsuz döngüye girmeden işlemi güvenle durdurur.

### 10. Neden en fazla 3 değerlendirme / düzeltme turu sınırı koydunuz?
İlk 3 aday doğru türün büyük çoğunluğunu kapsar; 3'ten fazla tur hem API gecikmesini artırır hem de düşük olasılıklı yanlış bir adayın zorla kabul edilme riskini büyütür. Sabit bir üst sınır (`MAX_EVAL_ROUNDS = 3`) ajanın sonsuz döngüye girmesini garanti altına alır.

### 11. Editör puanı (85–100/100) bilimsel doğruluğu kanıtlar mı?
**Hayır.** Editör puanı açık kurallarla bilimsel adın metinde korunmasını, Türkçe/İngilizce tutarlılığını, Instagram 2.200 karakter ve hashtag sınırlarını ve tekrar temizliğini denetler. Bilimsel doğruluk ise GBIF ve Wikipedia kaynak doğrulamasından gelir; bu ikisini birbirinden ayırarak sunuyoruz.

### 12. Önceki modeller neden başarısız oldu?
- **Gemma 3 4B / Gemma 4 E4B (görsel modda):** Genel amaçlı küçük VLM'ler ince taneli kuş türlerinde zayıftır; ayrıca Gemma 4 E4B (6,6 GB) 4 GB VRAM'e sığmadığı için sistem RAM'ine taşmış (%96 RAM, 5,66 GB) ve ciddi yavaşlamaya yol açmıştır.
- **525 sınıflı EfficientNet:** Kapalı küme olduğu ve Türkiye kuşlarını yeterince kapsamadığı için Ak kuyruksallayanı Kuzey Amerika türü olan *Gray Catbird* olarak sınıflandırmıştır.

### 13. RAM sorununu yeni mimaride nasıl çözdünüz?
**Sıralı Bellek Yönetimi** kullandık: BioCLIP 1 yalnızca 599 MB boyutundadır ve CPU'da 0,17 saniyede (~1,51 GB tepe RAM ile) çalışır. İçerik üretimi için yerel Gemma 4 çağrılacaksa önce BioCLIP bellekten boşaltılır (`gc.collect()`), Gemma 4 yalnızca metin modunda (`num_ctx=2048`) çalıştırılır ve iş bitince `keep_alive: 0` ile hemen bellekten çıkarılır.

### 14. Testleri nasıl gerçekleştirdiniz ve başarıyı nasıl ölçtünüz?
10 yaygın Türkiye kuşu (birbirine benzeyen Kerkenez ve Küçük kerkenez dahil) + 7 sınır durumu (bulanık, uzakta, iki kuşlu, kedi, kapsam dışı Kuzey kardinali, internet kesintisi, API hatası) olmak üzere toplam **17 gerçek senaryo** çalıştırdık. Top-1/Top-3/Top-5 doğruluk, analiz süresi, RAM tüketimi, yanlış tahminlerde durdurma başarısı ve kaynak doğrulama oranını ölçtük.

### 15. Projenin sınırlılıkları nelerdir ve gelecekte nasıl geliştirilebilir?
- **Sınırlılıklar:** 10 türlük standart test seti net portrelerden oluşur (saha fotoğraflarında doğruluk düşebilir); aynı karede iki farklı kuş varsa baskın olanı seçer; çok uzaktaki küçük kuşlarda kırpma gerekir; Meta Instagram Graph API İşletme hesabı ve kamusal HTTPS sunucu istediği için doğrudan otomatik paylaşım yerine paylaşıma hazır paket sunulur.
- **Gelecek çalışmalar:** Öncesinde hafif bir YOLO kuş nesne tespiti eklenerek uzaktaki veya çoklu kuşların otomatik kırpılması, daha geniş saha veri setiyle kapsamlı doğrulama yapılması ve isteğe bağlı bulut depolama ile Meta Graph API entegrasyonu tamamlanabilir.
