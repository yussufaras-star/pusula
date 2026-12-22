"""SONAR-41 satış davranış çerçevesi, Rexven dili.

Kaynak: Arena content/sonar41/framework.json (sürüm 1) + tenants/rexven/sonar.json
(Rexven uyarlaması; kaynağında TASLAK, gözden geçirilecek). Kodlar ve boyutlar sabittir,
yalnız ad ve tanım sektöre uyarlanır. Güncellemek için bu iki dosyadan yeniden üretilir.
"""

from __future__ import annotations

DIMS: dict[str, str] = {
    "K1": "Karşılama ve Teşhis",
    "K2": "Deneyim ve Değer Sunumu",
    "K3": "İtiraz ve Müzakere",
    "K4": "Kapama ve Karar",
    "K5": "Takip, İlişki ve Süreç"
}

BEHAVIORS: dict[str, dict[str, str]] = {
    "B01": {
        "dim": "K1",
        "name": "Açılışta kendini ve amacı tanıtma",
        "def": "İlk cümlelerde adını, Rexven'i ve görüşmenin amacını müşterinin kendi talebine bağlayarak net söyler; \"müsait misiniz / uygun musunuz\" diye sormaz, müşteriyi konuşturan bir soruyla devam eder. Müşteri kendiliğinden müsait olmadığını söylerse tek bir değer cümlesi ya da kısa bir soruyla ilgisini canlı tutar ve geri arama zamanını birlikte belirler (B34)."
    },
    "B02": {
        "dim": "K1",
        "name": "Sıcak ve kişisel karşılama",
        "def": "Müşteriye adıyla hitap eder, ilk temasta güven ve samimiyet hissettirir."
    },
    "B03": {
        "dim": "K1",
        "name": "Temas nedenini öğrenme",
        "def": "Formu neden doldurduğunu ya da toplantıyı neden istediğini açık uçlu soruyla öğrenir."
    },
    "B04": {
        "dim": "K1",
        "name": "Mevcut e-ticaret durumunu keşfetme",
        "def": "Şu an satış yapıp yapmadığını, hangi platform ve tedarikçileri kullandığını, neyin işe yarayıp neyin yaramadığını sorar."
    },
    "B05": {
        "dim": "K1",
        "name": "Kullanım ihtiyacını netleştirme",
        "def": "Hedefini (ek gelir, tam zamanlı iş, kendi markası), ayırabileceği zamanı ve gerçek ihtiyacını somut örneklerle ortaya çıkarır."
    },
    "B06": {
        "dim": "K1",
        "name": "Bütçe ve ödeme yöntemini netleştirme",
        "def": "Bütçe aralığını ve nasıl ödemeyi düşündüğünü (tek çekim, kartla taksit, havale) incitmeden öğrenir; müşterinin tutarına göre ödeme planı varmış gibi sormaz."
    },
    "B07": {
        "dim": "K1",
        "name": "Karar vericiyi ve süreci belirleme",
        "def": "Kararı kimin, nasıl ve kiminle vereceğini öğrenir."
    },
    "B08": {
        "dim": "K1",
        "name": "Değerlendirilen rakipleri öğrenme",
        "def": "Başka hangi tedarikçi, platform, eğitim ya da mentorluk programlarına baktığını sorar."
    },
    "B09": {
        "dim": "K1",
        "name": "Satın alma zamanını öğrenme",
        "def": "Ne zaman başlamak istediğini ve ilk satış için zaman beklentisini netleştirir; ikisini ayrı sorularla, cevabı dinleyerek sorar."
    },
    "B10": {
        "dim": "K2",
        "name": "İhtiyaca bağlı paket önerme",
        "def": "Teşhisten sonra duyduğu hedef ve duruma göre tek paketi (Plus, Premium ya da Pro) gerekçesiyle önerir; ihtiyaç netleşmeden paket ve fiyat saymaz, iki paketi yan yana dizip seçimi müşteriye bırakmaz (ikinci paketi yalnız müşteri sorarsa ya da deneyimli müşteride bütçe engeli çıkarsa anlatır; sıfırdan başlayanı mentorsuz pakete indirmez); özellik listesi okumaz."
    },
    "B11": {
        "dim": "K2",
        "name": "Özelliği müşteri faydasına çevirme",
        "def": "Her özelliği müşterinin söylediği bir ihtiyaca bağlar."
    },
    "B12": {
        "dim": "K2",
        "name": "Rexven farkı ve ürün hakimiyeti",
        "def": "Tedarik ağı, eğitim ve destek farkını gerçek örneklerle somut anlatır; Rexven'in fiyat, paket, ödeme ve süreç bilgisini kesin ve doğru verir, bilmediğini tahmin etmez."
    },
    "B13": {
        "dim": "K2",
        "name": "Yatırımın getirisi argümanı",
        "def": "Paket ücretini kazanç potansiyeli, zaman tasarrufu ve pahalı hatalardan kaçınma üzerinden ikna edici anlatır; kazanç garantisi vermez."
    },
    "B14": {
        "dim": "K2",
        "name": "Güvenilirlik ve kanıt",
        "def": "Rexven'in güvenilirliğini gerçek satıcı sonuçları ve referanslarla destekler."
    },
    "B15": {
        "dim": "K2",
        "name": "Online toplantı ya da mentör görüşmesi teklif etme",
        "def": "Bir sonraki görüşmeyi (online toplantı, Pro adayında mentör görüşmesi) önerir ve müşterinin hedefine göre kurgular."
    },
    "B16": {
        "dim": "K2",
        "name": "Somut ve görsel sunum",
        "def": "Toplantıda paneli, örnek ürünleri ve gerçek satıcı örneklerini gösterir; telefonda canlı ve somut tasvir eder."
    },
    "B17": {
        "dim": "K2",
        "name": "Rakibi kötülemeden ayrışma",
        "def": "Rakiple kıyasta saygılı kalır, farkı müşteri faydası üzerinden kurar."
    },
    "B18": {
        "dim": "K3",
        "name": "İtirazı dinleme ve kabul etme",
        "def": "Sözü kesmeden dinler, itirazın haklı yanını kabul eder."
    },
    "B19": {
        "dim": "K3",
        "name": "Gerçek itirazı izole etme",
        "def": "Bahane ile gerçek engeli ayırır: başka bir engel var mı diye sorar."
    },
    "B20": {
        "dim": "K3",
        "name": "Fiyat itirazında önce değer",
        "def": "Fiyat itirazında indirime koşmaz, önce değeri yeniden kurar."
    },
    "B21": {
        "dim": "K3",
        "name": "Mevcut sistem ve geçiş itirazı",
        "def": "Mevcut tedarikçisinden ya da önceki yatırımından vazgeçme kaygısını şeffaf gerekçelerle yönetir, geçiş riskini küçültecek adım önerir."
    },
    "B22": {
        "dim": "K3",
        "name": "Erteleme ve kampanya bekleme itirazı",
        "def": "Beklemenin maliyetini ve riskini dürüstçe gösterir."
    },
    "B23": {
        "dim": "K3",
        "name": "Finansman ve ödeme itirazı",
        "def": "Ödeme engelinde alternatif yollar arar ve sunar: önce kartla taksit ve aylık karşılık; sıfırdan başlayan müşteriyi mentorsuz pakete ya da ücretsiz üyeliğe indirmez, daha uygun paketi yalnız deneyimli müşteriye ya da müşteri sorarsa önerir."
    },
    "B24": {
        "dim": "K3",
        "name": "Karşılıksız taviz vermeme",
        "def": "Taviz vermeden önce karar taahhüdü ister."
    },
    "B25": {
        "dim": "K3",
        "name": "Rakip teklif karşısında sakin kalma",
        "def": "Rakip teklif duyunca panik ve fiyat yarışına girmez."
    },
    "B26": {
        "dim": "K4",
        "name": "Satın alma sinyallerini fark etme",
        "def": "Paket farkı, ödeme, başlangıç tarihi ve ilk adımlar soruları gibi sinyalleri yakalar."
    },
    "B27": {
        "dim": "K4",
        "name": "Deneme kapanışı yapma",
        "def": "Yol ortasında küçük onaylar alır."
    },
    "B28": {
        "dim": "K4",
        "name": "“Düşüneyim”i sorgulama",
        "def": "Neyi düşüneceğini nazikçe sorar, düşünülecek konuyu masada çözer."
    },
    "B29": {
        "dim": "K4",
        "name": "Net sonraki adım önerme",
        "def": "Görüşmeyi tarih ve saatli somut bir adımla bitirir."
    },
    "B30": {
        "dim": "K4",
        "name": "Diğer karar vericiyi sürece katma",
        "def": "Eşi, aileyi ya da iş ortağını online toplantıya veya karar görüşmesine davet eder."
    },
    "B31": {
        "dim": "K4",
        "name": "Kapanış sorusunu açıkça sorma",
        "def": "Uygun anda siparişi ya da kararı açıkça ister."
    },
    "B32": {
        "dim": "K4",
        "name": "Dürüst aciliyet yaratma",
        "def": "Stok, teslim ya da fiyat dönemi gibi gerçek nedenlerle aciliyet kurar."
    },
    "B33": {
        "dim": "K4",
        "name": "Teklifi net ve süreli sunma",
        "def": "Teklifi yazılı, anlaşılır ve geçerlilik süresiyle sunar."
    },
    "B34": {
        "dim": "K5",
        "name": "Takip için zaman taahhüdü alma",
        "def": "Bir sonraki temas için gün ve saati müşteriyle birlikte belirler."
    },
    "B35": {
        "dim": "K5",
        "name": "Takibi önceki görüşmeye bağlama",
        "def": "Takip aramasına önceki görüşmeden somut bir referansla başlar."
    },
    "B36": {
        "dim": "K5",
        "name": "Takipte yeni değer getirme",
        "def": "“Ne düşündünüz?” yerine yeni bilgi, stok ya da çözüm getirir."
    },
    "B37": {
        "dim": "K5",
        "name": "Ulaşılamayan müşteriye çok kanallı temas",
        "def": "Arama, mesaj ve e-postayı planlı biçimde kullanır."
    },
    "B38": {
        "dim": "K5",
        "name": "Kayıp nedenini öğrenme",
        "def": "Müşteri vazgeçse bile gerçek nedeni nazikçe öğrenir."
    },
    "B39": {
        "dim": "K5",
        "name": "CRM'e eyleme dönük not",
        "def": "Notu ihtiyaç, engel, karar verici ve sonraki adımla yazar."
    },
    "B40": {
        "dim": "K5",
        "name": "Kaybetse de ilişkiyi koruma",
        "def": "Kapıyı açık bırakan, saygılı bir kapanış yapar."
    },
    "B41": {
        "dim": "K5",
        "name": "Profesyonel dil, ton ve ritim",
        "def": "Kısa, net, saygılı konuşur; monolog yapmaz, müşteriyi konuşturur."
    }
}

CRM_CRITERIA: dict[str, dict[str, str]] = {
    "C1": {
        "name": "Durum doğruluğu",
        "def": "Seçilen durum ve sonraki adım görüşmede gerçekten olanla birebir uyumlu."
    },
    "C2": {
        "name": "İhtiyaç ve profil",
        "def": "İlgilendiği paket, hedefi, mevcut e-ticaret durumu, bütçe ve ayırabileceği zaman bilgisi kayıtta."
    },
    "C3": {
        "name": "Gerçek engel",
        "def": "Yüzeysel “düşünecek” yerine müşterinin asıl engeli ya da itirazı yazılmış."
    },
    "C4": {
        "name": "Karar süreci",
        "def": "Karar verici, karar zamanı ve karara etki eden kişiler kayıtta."
    },
    "C5": {
        "name": "Sonraki adım ve tarih",
        "def": "Müşteriyle mutabık kalınmış, tarih ve saatli somut bir adım var."
    },
    "C6": {
        "name": "Nesnellik ve devralınabilirlik",
        "def": "Gözlem diliyle yazılmış; başka bir danışman okuyup kaldığı yerden devam edebilir. Kayıp nedeni doğru kategoride, gereksiz yere “Diğer” yok. Özel hayata dair gereksiz bilgi yok."
    }
}

DIM_KEYS: tuple[str, ...] = tuple(DIMS)
CODES: tuple[str, ...] = tuple(BEHAVIORS)
CRM_KEYS: tuple[str, ...] = tuple(CRM_CRITERIA)


def rubric_text(team: str = "edinme") -> str:
    """Analiz talimatına girecek davranış ve CRM ölçütü listesi."""
    dims, behaviors, crm = framework(team)
    lines: list[str] = []
    for key, name in dims.items():
        lines.append(f"{key} · {name}")
        for code, b in behaviors.items():
            if b["dim"] == key:
                lines.append(f"  {code} {b['name']}: {b['def']}")
    lines.append("CRM notu ölçütleri")
    for code, c in crm.items():
        lines.append(f"  {code} {c['name']}: {c['def']}")
    return "\n".join(lines)


# --- elde tutma uyarlaması ------------------------------------------------------------
# Satış sonrası ekibin (yenileme, Re-Co, üst paket, iptal riski) mevcut müşteriyle görüşmeleri
# için. Kodlar ve boyutlar aynıdır; yalnız ad ve tanım elde tutmaya uyarlanır, böylece puanlar
# edinmeyle aynı ölçekte kalır (yönetici, 4 Aralık 2026). TASLAK: gözden geçirilecek.

RETENTION_DIMS: dict[str, str] = {
    "K1": "Karşılama ve Durum Teşhisi",
    "K2": "Değeri Hatırlatma ve Öneri",
    "K3": "İtiraz, İptal ve Müzakere",
    "K4": "Yenileme ve Karar",
    "K5": "Takip, İlişki ve Süreç",
}

_RETENTION: dict[str, tuple[str, str]] = {
    "B01": ("Açılışta kendini ve amacı tanıtma", "İlk cümlelerde adını, Rexven'i ve aramanın amacını müşterinin üyeliğine bağlayarak net söyler (ör. üyelik bitişi, son destek talebi); \"müsait misiniz / uygun musunuz\" diye sormaz, müşteriyi konuşturan bir soruyla devam eder. Müşteri kendiliğinden müsait olmadığını söylerse tek bir değer cümlesi ya da kısa bir soruyla ilgisini canlı tutar ve geri arama zamanını birlikte belirler (B34)."),
    "B02": ("Sıcak ve kişisel karşılama", "Müşteriye adıyla hitap eder, onu tanıdığını ve Rexven müşterisi olarak önemsendiğini hissettirir."),
    "B03": ("Müşterinin gündemini öğrenme", "Müşteri aradıysa nedenini, Rexven aradıysa müşterinin şu anki gündemini açık uçlu soruyla öğrenir."),
    "B04": ("Kullanım ve sonuç durumunu keşfetme", "Paneli, eğitimleri ve desteği ne kadar kullandığını, mağazasının durumunu, satış yapıp yapmadığını sorar."),
    "B05": ("Memnuniyeti ve takıldığı noktayı netleştirme", "Neyin işine yaradığını, nerede takıldığını ve önümüzdeki dönemdeki hedefini somut örneklerle ortaya çıkarır."),
    "B06": ("Yenileme bütçesi ve ödeme yöntemini netleştirme", "Yenileme ya da üst paket için bütçesini ve nasıl ödemeyi düşündüğünü (tek çekim, kartla taksit, havale) incitmeden öğrenir; müşterinin tutarına göre ödeme planı varmış gibi sormaz."),
    "B07": ("Karar vericiyi ve süreci belirleme", "Yenileme kararını kimin, nasıl ve kiminle vereceğini öğrenir."),
    "B08": ("Alternatif arayışını öğrenme", "Başka bir program, tedarikçi, eğitim ya da mentorluk arayışı olup olmadığını sorar."),
    "B09": ("Yenileme zamanını netleştirme", "Üyeliğin bitişini ve müşterinin karar vereceği tarihi netleştirir."),
    "B10": ("İhtiyaca bağlı yenileme ya da üst paket önerme", "Duyduğu kullanım ve hedefe göre yenilemeyi, Re-Co'yu, Premium'a geçişi ya da Plus'ı tek öneri olarak gerekçesiyle sunar; seçenekleri yan yana dizip seçimi müşteriye bırakmaz; özellik listesi okumaz."),
    "B11": ("Özelliği müşteri faydasına çevirme", "Her özelliği müşterinin kendi kullanımında söylediği bir ihtiyaca bağlar."),
    "B12": ("Aldığı değeri hatırlatma ve ürün hakimiyeti", "Müşterinin bu dönemde Rexven'den aldığı eğitim, destek, ürün ya da satış kazanımlarını onun kendi örnekleriyle hatırlatır; Rexven'in paket, yenileme, ödeme ve süreç bilgisini kesin ve doğru verir, bilmediğini tahmin etmez."),
    "B13": ("Devam etmenin getirisi argümanı", "Yenileme ücretini devam etmenin kazancı ve yarıda bırakmanın kaybı üzerinden anlatır; kazanç garantisi vermez."),
    "B14": ("Güvenilirlik ve kanıt", "Devam etmenin değerini benzer durumdaki gerçek satıcı sonuçlarıyla destekler."),
    "B15": ("Destek ya da mentör görüşmesi teklif etme", "Takıldığı noktaya göre destek oturumu, mentör görüşmesi ya da online toplantı önerir ve müşterinin hedefine göre kurgular."),
    "B16": ("Somut yol haritası sunma", "Önümüzdeki dönem için yapılacakları adım adım, müşterinin durumuna göre somutlaştırır."),
    "B17": ("Rakibi kötülemeden ayrışma", "Başka programla kıyasta saygılı kalır, farkı müşteri faydası üzerinden kurar."),
    "B18": ("Şikâyeti ve itirazı dinleme, kabul etme", "Sözü kesmeden dinler, savunmaya geçmez, şikâyetin ya da itirazın haklı yanını kabul eder."),
    "B19": ("Gerçek nedeni izole etme", "İptal ya da yenilememe isteğinin altındaki asıl nedeni bahaneden ayırır: başka bir engel var mı diye sorar."),
    "B20": ("Fiyat itirazında önce değer", "Yenileme fiyatı itirazında indirime koşmaz, önce aldığı ve alacağı değeri yeniden kurar."),
    "B21": ("Sonuç alamama itirazı", "\"İşe yaramadı / satış yapamadım\" itirazını müşteriyi suçlamadan dinler, nedenini anlar ve somut bir çözüm adımı önerir."),
    "B22": ("Erteleme ve kampanya bekleme itirazı", "Ara vermenin ya da beklemenin maliyetini ve riskini dürüstçe gösterir."),
    "B23": ("Finansman ve ödeme itirazı", "Ödeme engelinde önce taksit ve aylık karşılık gibi yolları arar; satışı henüz oturmamış, mentora ihtiyacı süren üyeyi mentorsuz pakete indirmez, daha uygun paketi yalnız buna ihtiyacı olmayan ya da soran üyeye önerir."),
    "B24": ("Karşılıksız taviz vermeme", "İndirim, süre uzatma ya da ek hizmet vermeden önce yenileme taahhüdü ister."),
    "B25": ("Rakip teklif karşısında sakin kalma", "Rakip teklif duyunca panik ve fiyat yarışına girmez."),
    "B26": ("Yenileme sinyallerini fark etme", "Yeni dönem planı, ödeme, paket farkı ve devam soruları gibi sinyalleri yakalar."),
    "B27": ("Deneme kapanışı yapma", "Yol ortasında küçük onaylar alır."),
    "B28": ("“Düşüneyim”i sorgulama", "Neyi düşüneceğini nazikçe sorar, düşünülecek konuyu masada çözer."),
    "B29": ("Net sonraki adım önerme", "Görüşmeyi tarih ve saatli somut bir adımla bitirir."),
    "B30": ("Diğer karar vericiyi sürece katma", "Eşi, aileyi ya da iş ortağını yenileme görüşmesine davet eder."),
    "B31": ("Yenileme kararını açıkça sorma", "Uygun anda yenilemeyi ya da üst paketi açıkça ister."),
    "B32": ("Dürüst aciliyet yaratma", "Üyelik bitişi, dönem fiyatı ya da kesintisiz devam gibi gerçek nedenlerle aciliyet kurar."),
    "B33": ("Teklifi net ve süreli sunma", "Yenileme teklifini yazılı, anlaşılır ve geçerlilik süresiyle sunar."),
    "B34": ("Takip için zaman taahhüdü alma", "Bir sonraki temas için gün ve saati müşteriyle birlikte belirler."),
    "B35": ("Takibi önceki görüşmeye bağlama", "Takip aramasına önceki görüşmeden ya da destek kaydından somut bir referansla başlar."),
    "B36": ("Takipte yeni değer getirme", "“Ne düşündünüz?” yerine yeni bilgi, çözüm ya da müşteriye özel bir öneri getirir."),
    "B37": ("Ulaşılamayan müşteriye çok kanallı temas", "Arama, mesaj ve e-postayı planlı biçimde kullanır."),
    "B38": ("Ayrılma nedenini öğrenme", "Müşteri yenilemese ya da iptal etse bile gerçek nedeni nazikçe öğrenir."),
    "B39": ("CRM'e eyleme dönük not", "Notu müşterinin durumu, memnuniyeti, riski, yenileme kararı ve sonraki adımla yazar."),
    "B40": ("Ayrılsa da ilişkiyi koruma", "Kapıyı açık bırakan, saygılı bir kapanış yapar."),
    "B41": ("Profesyonel dil, ton ve ritim", "Kısa, net, saygılı konuşur; monolog yapmaz, müşteriyi konuşturur."),
}

RETENTION_BEHAVIORS: dict[str, dict[str, str]] = {
    code: {"dim": BEHAVIORS[code]["dim"], "name": name, "def": text} for code, (name, text) in _RETENTION.items()
}

RETENTION_CRM: dict[str, dict[str, str]] = {
    **CRM_CRITERIA,
    "C2": {
        "name": "Müşteri durumu",
        "def": "Paketi, üyelik bitişi, kullanım düzeyi, memnuniyeti ve önümüzdeki dönem hedefi kayıtta.",
    },
    "C3": {
        "name": "Gerçek risk ve engel",
        "def": "Yüzeysel “düşünecek” yerine yenilememe riski, şikâyet ya da asıl engel yazılmış.",
    },
    "C4": {
        "name": "Yenileme kararı",
        "def": "Karar verici, yenileme kararı ve karar zamanı kayıtta.",
    },
}

EDINME, ELDE = "edinme", "elde"
TEAMS: tuple[str, ...] = (EDINME, ELDE)


def framework(team: str = EDINME) -> tuple[dict[str, str], dict[str, dict[str, str]], dict[str, dict[str, str]]]:
    """(boyutlar, davranışlar, CRM ölçütleri) — ekibe göre."""
    if team == ELDE:
        return RETENTION_DIMS, RETENTION_BEHAVIORS, RETENTION_CRM
    return DIMS, BEHAVIORS, CRM_CRITERIA
