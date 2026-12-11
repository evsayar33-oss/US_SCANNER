# ABD — Fundamental Shock Intelligence (FSI)

**Aktif kapsam: yalnız temel analiz.** `FSI_FUNDAMENTAL_DISCOVERY_2`.

Amaç küçük/sığ tahtalarda olağandışı fiyat hareketlerine eşlik eden veya öncülük eden şirket ve ekonomik olayları endeks geneli araştırmaktır. Teknik indikatör stratejisi, fiyat/hacim kombinasyonu veya otomatik emir yoktur. Fiyat, işlem hacmi ve endeks likidite evrenini, şokları, karşılaştırmalı getirileri ve olay sonrası etkiyi ölçer. Giriş hipotezi girdisi değildir; kayıtlı çıkış politikalarında risk ve fiyat yolu ölçümü ayrıca yapılır. Likidite, önceki işlem değerinden elde edilen yaklaşık ölçümdür, gerçek emir defteri derinliği değildir.

## Otonom araştırma
- Açıklama, finansal rapor, sözleşme, ortaklık, regülasyon, değerleme haberi ve makro olay aileleri; kaynak türleri ayrı tutulur. Teknik haberler, fiyat kaynaklı çarpan değişimleri ve belirsiz olaylar temel hipotez olarak kullanılmaz.
- Finansal oranlar, büyüme, çeyrek/yıl değişimi, büyüme ivmesi, borç, özkaynak, nakit, kârlılık, serbest dolaşım, olay önem derecesi ve birlikte gözlenen temel olaylar. Piyasa fiyatına bağlı ölçütler hipotezlerden çıkarıldı.
- 0–4 koşullu kombinasyonlar; pozitif/negatif/mutlak değişim, üst/alt eşik, birleştirme mantığı, 1/3/5/10/20 seans ve iki yön. Olay aileleri ve kaynaklar ayrı, aynı hipotez kanonik kimlikle tekilleştirilir. Her döngü en fazla 6 yeni hipotez.
- Eksik veri sinyal değildir. Yeni sonuçlar gerçek gözlem zamanından itibaren kaydedilir. Kaynağın hangi tarihte erişilebilir olduğu bilinmeyen bilançolar geriye taşınmaz. Geçmiş kaynak olayları ayrı arşivsel ilişki çalışmasıdır; nedensellik kanıtı değildir.
- Başarısız hipotezlerin alternatifleri yalnız geliştirme hisselerinden elde edilen kanıtla üretilir; bağımsız hisseler, zaman blokları ve eşleşmiş kontroller sonuç doğrulaması içindir. Fiyat şoku sıklığı, yönü, karşılaştırmalı getiri ve örnek sayısı kaydedilir. Yetersiz veri geri dönüş kuyruğuna girer. Sınırlar: 256 aktif ve 100.000 benzersiz aday; sonsuz formül veya kârlılık garantisi yoktur.
- Eski teknik keşif, sabit 60 fiyat hipotezi, teknik PBO/DSR, karışık girdili ML ve bağımsız teknik radar çalışmaları emekli edildi. Önceki kanıtlar ve tamamlanmamış eski kayıtlar `retired_discovery`, `retired_pending` ve eski durum dallarında saklanır; yeni temel kanıtlarla birleştirilmez. Yeni temel hipotezlerde PBO/DSR için hizalanmış yeterli veri henüz yoktur.

## Kalıcı araştırma talimatı
- Makul ve tanımlı araştırma evreninin bütün erişilebilir kombinasyonları yeterli veri ile gerçekten ölçülmüş, bekleyen bağımsız doğrulamalar bitmiş ve hiçbir pozitif sonuç kalmamışsa araştırma durmaz. Yeni eşikler, hesaplamalar, olay türleri ve yeni değişkenler denenir. Temel aileler önceliklidir; bu koşul kanıtlanırsa teknik göstergeler ve temel olayla sentezleri de ayrı, yeni sürümlü bir araştırma hattı olarak denenebilir. Teknik girişler mevcut temel hatta otomatik karıştırılmaz; bu koşullu genişleme bir sonraki araştırma sürümünün görevidir.
- Eksik veri, bekleyen sonuç, işlem bütçesi veya kapasite sınırı bütün olasılıkların tükendiğinin kanıtı değildir. Pozitif sonuç üretmek için doğrulama eşikleri gevşetilmez; hipotez eşikleri değiştirilir, eski kanıtlar korunur. Yeni bağımsız ileri ölçüm gerekir.

## Çıkış araştırması (FSI_EXIT_1)
- Aynı temel giriş olayında iki yön ayrı ölçülür: 1/3/5/10/20 seans sabit tutma; farklı zarar durdur/kâr al çiftleri; hareketli kâr koruma; üç seansta ilerleme yoksa çıkış; sonradan gözlenen ters yönlü finansal değişim; temel değişim ve hareketli koruma birleşimi.
- Politikalar yeni temel olay kaydında dondurulur. Geçmiş kayıtlar sessizce yeni stratejiye dönüştürülmez. Tam 20 seans yolları olgunlaşınca aynı örnekler üzerinde ölçüm yapılır. Gün sonu tetikleyicisi sonraki seans açılışından hesaplanır; fiyat boşlukları gerçekleşen açılışa yansır. Sabit süre sonu kapanışı önceden belirlenir. Gün içi gerçekleşme, tavan/taban veya satış emri garantisi verilmez.
- Kaynağı zamanında gözlenen ters finansal değişim çıkış hipotezidir; belirsiz haber yönü uydurulmaz. Maliyetler 35/70/150 baz puan, endekse göre fazla getiri, 20 günlük sabit çıkışa göre fark, kapanış bazlı olumsuz/olumlu hareket, tutma süresi ve çıkış nedeni kaydedilir.
- Sonuçlar kaynak ve olay ailesi, yön, geliştirme/bağımsız hisse grubu ve zaman bloğuna ayrılır. Aynı olayın alternatifleri kıyaslanır. Aday yalnız geliştirme grubunda sıralanır; bağımsız hisse grubunun sonucu ayrı doğrulanır, yeni aday seçmek için kullanılmaz. Kanıt birikmeden kazanan veya işlem onayı verilmez. Likidite ve açığa satışın fiilen mümkün olması doğrulanmadığından iki yön yalnız araştırma amaçlıdır.

## Çalıştırma ve kayıt
- [Aktif FSI kayıtları](../../tree/fsi-state), [GitHub Actions](../../actions).
- Hafta içi günde 4 otomatik döngü. `python -m unittest discover -s tests -v` ve `python fsi.py`.
- `latest.json` araştırma kapsamını, aktif temel hipotezleri, şokları ve kaynak durumunu gösterir; `state.json` kalıcı bellek; `receipts/` ölçüm makbuzları.
- Emir, canlı işlem onayı veya garantili neden tespiti yoktur.

## Veri kaynakları
- SEC için `SEC_CONTACT_EMAIL` gerçek ulaşılabilir iletişim e-postası. SEC belgeleri kısmi veya erişilemezse şirket finansal gözlemleri ve haberler devam eder; kaynak eksikleri raporlanır.

- İsteğe bağlı Telegram: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`. Yalnız yeni yeterli araştırma kanıtı veya sürekli kritik sorun bildirimi.


## Kapasite ve kalıcı araştırma kanıtı
- [Repository Guardian](../../actions/workflows/repository_guardian.yml) günlük kapasite, Git/Release/artifact/cache, kaynak kullanımı, öngörülü arşiv koruması ve arşiv geri yükleme kontrolü yapar. [Sağlık raporu](../../tree/ops-health) ve [kritik onarım](docs/CRITICAL_REPAIR.md).
- FSI `checkpoint.json` SHA-256 ve boyutla `state.json`, `latest.json` ve yeni anlamlı araştırma makbuzunu bağlar. 8 MiB üzerindeki durum, en çok 4 MiB'lık sıralı Git parçalarına ayrılır; eski commitler ve bütün `receipts/` korunur. Küçük durum dosyası eski okuyucularla uyumludur. Büyük durumda tam JSON'u `python scripts/fsi_checkpoint.py restore /path/to/fsi-state /existing-directory/state.json` ile üretin. Git'in kendi kayıpsız sıkıştırma ve değişmeyen blob tekrar kullanımından yararlanılır; tam yedek kopyası her seferinde eklenmez.
- Çalışma öncesi ve kayıt sırasında ölçülen RAM/disk yeterliliği, 128 MiB mantıksal güvenlik sınırı, SHA-256 geri yükleme kontrolü ve fast-forward yayın. Yetersiz kaynakta eski uzak kayıt korunur; araştırma eşiği ve veri kapsamı değiştirilmez. 96 MiB ön uyarı; daha ileri büyümede ölçülen kaynaklarla yeni mimari değerlendirilmelidir. Bu sınırlar hesap kotası değildir.
- `fsi-state` üzerindeki mevcut ve gelecekteki makbuzların pozitif/negatif/bekleyen sınıfları değişmez. Hiçbir strateji otomatik işlem onayı kazanmaz. Guardian yalnız gerçek kritik operasyon sorunlarını mevcut Telegram ayarlarıyla yönlendirir; eksik ayarda repo makbuzu/bağımsız denetim gerekir.

- Üretim FSI döngüsü, araştırma kurallarını etkilemeden gerçek runner RAM/disk ölçümlerini Actions loguna yazar. Son rapor ve tekil makbuz için mevcut yazma sınırının %80'inde erken uyarı; tüm makbuzların toplamı için ayrı büyüme izlemesi yapılır. Parçalama tek başına sıkıştırma oranı garantisi değildir; ölçülen Git alanı ve zaman eğilimi esas alınır.
