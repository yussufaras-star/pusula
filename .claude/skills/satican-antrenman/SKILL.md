---
name: satican-antrenman
description: SatıCan (Rexven yapay zekâ satışçısı) antrenman turu — sanal müşteriyle deneme görüşmesi, SONAR-41 puanlama, hatalardan ders. "SatıCan'ı eğit", "antrenman yap", "SatıCan turu" denince.
---

# SatıCan antrenmanı

API anahtarı yok; görüşmeyi ve puanlamayı bu oturumdaki alt ajanlar yapar. Her müşteri tipi için:

0. **Senaryo seç:** hazır tipler + gerçek müşteriler. `python scripts/satican_session.py real --n 6`
   gerçek kaybedilmiş/kazanılmış görüşmelerden müşteri verir (`gercek:<id>`). Turun en az yarısı gerçek
   müşteri olsun; asıl ölçü "aynı müşteride SatıCan temsilciden iyi mi".
1. **Hazırla:** `python scripts/satican_session.py prepare --persona <tip> --out <Temp>/satican/<tip>`
   (tipler: `python scripts/satican_session.py personas`).
2. **Görüşme:** iki rol, tek alt ajan sırayla oynar ya da iki ajan karşılıklı:
   - SatıCan rolü YALNIZ `satican.md` talimatına uyar (beyinde olmayan fiyat/söz uydurmaz).
   - Müşteri rolü `musteri.md`'ye uyar, çekincesini hemen açmaz. Gerçek müşteride o görüşmedeki
     sözlerine ve tavrına sadık kalır; kolay ikna olmaz.
   - 12–30 konuşma sırası; transkript `Temsilci: ...` / `Müşteri: ...` satırları olarak `transkript.txt`.
3. **Puanla:** AYRI bir alt ajan (görüşmeyi yazmayan) `hakem.md` talimatı ve `schema.json` şemasıyla
   analiz eder → `analiz.json`. Alıntılar transkriptten birebir.
4. **Denetle:** `python scripts/satican_session.py check --persona <tip> --transcript ... --analysis ...`;
   hata varsa hakem düzeltir.
5. **Kaydet:** aynı komut `save` ile. Puanı ≤2 davranışların "doğrusu" taslak ders olur.
6. **Kör test:** tur sonunda `python scripts/satican_session.py blind --n 10`. Sonra temsilci kesitlerini
   temizle: `blind-export --dir <Temp>/satican/kor` → bir alt ajan YALNIZ ses-yazı hatalarını düzeltir
   (ör. "dexa.com" → "rexven.com", dolgu kelimeler), içeriğe, iddialara, hatalara dokunmaz → `blind-import --dir ...`.
   Bozuk yazım kesitin insan olduğunu ele verir. Yusuf panelde SatıCan > Kör test'ten puanlar (hakem insan).
7. **Özet:** Yusuf'a müşteri tipi başına puan, gerçek müşterilerde SatıCan − temsilci farkı, en sık 3 hata ve önerilen dersleri yaz; ders onayı
   panelde SatıCan > Bilgi'den (onaylanmadan beyne girmez).

Kurallar:
- SONAR-41 kuralı değişirse SatıCan'ın puanlaması da aynı talimatı kullanır (`conversations.ANALYSIS_SYSTEM`); ayrı kural yazma.
- Hakem cömert olmasın: SatıCan temsilcilerle aynı ölçütle ölçülür.
- Telefon/ses adımlarına Yusuf başlat demeden geçme.
- Yusuf'un her üslup düzeltmesi (sohbette, ses metninde, görüşmede) beyne kalıcı girer: "Üslup ve dil"
  bölümündeki (section "uslup") onaylı bilgiye "yanlış → doğrusu" satırı olarak eklenir. Yusuf'un kendi
  düzeltmesi onaylı sayılır; ayrı onay bekletme. Antrenmanda hakem bu listedeki kalıbı görürse hata sayar.
- Yusuf "temel kodlara yaz" derse ya da kalıp çeviri kokan bir mecaz/deyimse, ayrıca pusula/satican.py'deki
  STYLE_BANS listesine (desen, yanlış, doğrusu) eklenir: talimatta kesin yasak olarak yazılır ve antrenman
  görüşmesinde SatıCan'ın ağzından çıkarsa prepare() otomatik taslak ders düşer.

Sesli görüşmeler (SatıCan sayfası > SatıCan'la Görüş):
- `python scripts/satican_session.py sesli --out DIR` puanlanmamış sesli görüşmeleri yazar (müşteri sesle en az
  3 kez konuşmuş olmalı; yazıyla yapılan teknik denemeler gelmez). Her biri için alt ajan `DIR/hakem.md` talimatı ve
  `DIR/schema.json` şemasıyla `DIR/<no>/girdi.txt`'i SONAR-41'e göre puanlar (hakem cömert olmasın); sonra
  `check`/`save --persona sesli:<no> --yon gelen|giden --transcript DIR/<no>/transkript.txt --analysis ...` (yön ders başlığına Inbound/Outbound olarak yazılır).
- Dersler yalnız taslak olur. Yusuf panelde "Düzenle" ile doğrusunu kendi cümlesiyle yazar, onaylayınca beyne
  girer; onaysız hiçbir şey beyne girmez. Onaylanan ders ses ajanına kendiliğinden eşitlenir.
- Yusuf "görüşmeleri puanla" derse ya da yeni sesli görüşme varsa bu akışı çalıştır, sonucu (puan, ders sayısı,
  en önemli hata) kısa bildir.
