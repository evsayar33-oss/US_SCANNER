# ABD — Fundamental Shock Intelligence (FSI)

**Aktif kapsam: yalnız temel analiz.** `FSI_FUNDAMENTAL_DISCOVERY_2`.

Amaç küçük/sığ tahtalarda olağandışı fiyat hareketlerine eşlik eden veya öncülük eden şirket ve ekonomik olayları endeks geneli araştırmaktır. Teknik indikatör stratejisi, fiyat/hacim kombinasyonu veya otomatik emir yoktur. Fiyat, işlem hacmi ve endeks sadece likidite evrenini, şokları, karşılaştırmalı getirileri ve olay sonrası etkiyi ölçer; hipotez girdisi değildir. Likidite, önceki işlem değerinden elde edilen yaklaşık ölçümdür, gerçek emir defteri derinliği değildir.

## Otonom araştırma
- Açıklama, finansal rapor, sözleşme, ortaklık, regülasyon, değerleme haberi ve makro olay aileleri; kaynak türleri ayrı tutulur. Teknik haberler, fiyat kaynaklı çarpan değişimleri ve belirsiz olaylar temel hipotez olarak kullanılmaz.
- Finansal oranlar, büyüme, çeyrek/yıl değişimi, büyüme ivmesi, borç, özkaynak, nakit, kârlılık, serbest dolaşım, olay önem derecesi ve birlikte gözlenen temel olaylar. Piyasa fiyatına bağlı ölçütler hipotezlerden çıkarıldı.
- 0–4 koşullu kombinasyonlar; pozitif/negatif/mutlak değişim, üst/alt eşik, birleştirme mantığı, 1/3/5/10/20 seans ve iki yön. Olay aileleri ve kaynaklar ayrı, aynı hipotez kanonik kimlikle tekilleştirilir. Her döngü en fazla 6 yeni hipotez.
- Eksik veri sinyal değildir. Yeni sonuçlar gerçek gözlem zamanından itibaren kaydedilir. Kaynağın hangi tarihte erişilebilir olduğu bilinmeyen bilançolar geriye taşınmaz. Geçmiş kaynak olayları ayrı arşivsel ilişki çalışmasıdır; nedensellik kanıtı değildir.
- Başarısız hipotezlerin alternatifleri yalnız geliştirme hisselerinden elde edilen kanıtla üretilir; bağımsız hisseler, zaman blokları ve eşleşmiş kontroller sonuç doğrulaması içindir. Fiyat şoku sıklığı, yönü, karşılaştırmalı getiri ve örnek sayısı kaydedilir. Yetersiz veri geri dönüş kuyruğuna girer. Sınırlar: 256 aktif ve 100.000 benzersiz aday; sonsuz formül veya kârlılık garantisi yoktur.
- Eski teknik keşif, sabit 60 fiyat hipotezi, teknik PBO/DSR, karışık girdili ML ve bağımsız teknik radar çalışmaları emekli edildi. Önceki kanıtlar ve tamamlanmamış eski kayıtlar `retired_discovery`, `retired_pending` ve eski durum dallarında saklanır; yeni temel kanıtlarla birleştirilmez. Yeni temel hipotezlerde PBO/DSR için hizalanmış yeterli veri henüz yoktur.

## Çalıştırma ve kayıt
- [Aktif FSI kayıtları](../../tree/fsi-state), [GitHub Actions](../../actions).
- Hafta içi günde 4 otomatik döngü. `python -m unittest discover -s tests -v` ve `python fsi.py`.
- `latest.json` araştırma kapsamını, aktif temel hipotezleri, şokları ve kaynak durumunu gösterir; `state.json` kalıcı bellek; `receipts/` ölçüm makbuzları.
- Emir, canlı işlem onayı veya garantili neden tespiti yoktur.

## Veri kaynakları
- SEC için `SEC_CONTACT_EMAIL` gerçek ulaşılabilir iletişim e-postası. SEC belgeleri kısmi veya erişilemezse şirket finansal gözlemleri ve haberler devam eder; kaynak eksikleri raporlanır.

- İsteğe bağlı Telegram: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`. Yalnız yeni yeterli araştırma kanıtı veya sürekli kritik sorun bildirimi.
