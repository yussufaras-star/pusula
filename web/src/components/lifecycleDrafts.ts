// Otomatik takip maillerinin hazır adımları ve mail taslakları (Yusuf Aras, 7 Aralık).
// Ödeme dönemi gelmeden üç durum maili: 1. ay kurulum, 4. ay satış, 9. ay memnuniyet
// (yenileme kararından önce sorunu çözmeye zaman kalsın); bitişe 1 ay kala yenileme.
// Taslak Zoho'da şablon olarak yapıştırılır; ${Contacts.First Name} Zoho birleştirme alanıdır.
// Sorun bildirimi elde tutma operasyonu sorumlusuna gider.

export type Anchor = "baslangic" | "bitis";
export type Audience = "hepsi" | "yeni" | "yenileyen";

export interface Preset {
  key: string;
  label: string;
  draft: { name: string; anchor: Anchor; days: number; audience: Audience };
  subject: string;
  body: string;
}

const ESCALATION =
  "Çözülmeyen bir sorununuz olursa müşteriyi elde tutma operasyonu sorumlumuz Yusuf Aras'a doğrudan yazabilirsiniz: yusuf.aras@rexven.com";

const SIGN = "Sevgiler,\nRexven Müşteri Başarı Ekibi";

export const PRESETS: Preset[] = [
  {
    key: "onboarding",
    label: "Onboarding",
    draft: { name: "Hoş geldiniz · onboarding", anchor: "baslangic", days: 0, audience: "yeni" },
    subject: "Rexven'e hoş geldiniz: ilk adımlarınız",
    body: `Merhaba \${Contacts.First Name},

Rexven ailesine hoş geldiniz! Aboneliğiniz başladı ve bir yıl boyunca yanınızdayız.

İlk iki haftanızda şu üç adımı tamamlamanızı öneriyoruz:
1. Hesabınıza giriş yapıp mağaza ve profil bilgilerinizi tamamlayın.
2. Eğitimlerin başlangıç bölümünü izleyin.
3. İlk ürününüzü seçip mağazanızı açın.

Takıldığınız her noktada bu maile yanıt vermeniz yeterli; size en kısa sürede dönüş yapıyoruz.

${ESCALATION}

${SIGN}`,
  },
  {
    key: "ay1",
    label: "1. ay · kurulum",
    draft: { name: "1. ay · mağazanızı açtınız mı", anchor: "baslangic", days: 30, audience: "hepsi" },
    subject: "İlk ayınız nasıl geçti?",
    body: `Merhaba \${Contacts.First Name},

Rexven'deki ilk ayınızı geride bıraktınız. Nasıl gittiğini merak ediyoruz.

Bu maile tek harfle yanıt vermeniz yeterli:
A) Mağazamı açtım, satışlar başladı
B) Mağazamı açtım ama henüz satış yok
C) Henüz mağaza açamadım

B ya da C ise sizi arayıp nerede takıldığınıza birlikte bakalım; çoğu zaman tek bir görüşme yetiyor.

${ESCALATION}

${SIGN}`,
  },
  {
    key: "ay4",
    label: "4. ay · satışlar",
    draft: { name: "4. ay · satışlar nasıl gidiyor", anchor: "baslangic", days: 120, audience: "hepsi" },
    subject: "Satışlarınız nasıl gidiyor?",
    body: `Merhaba \${Contacts.First Name},

Rexven ile dördüncü ayınızdasınız. Satışlarınızın nasıl gittiğini sormak istedik.

- Satışlarınız beklediğiniz gibi gidiyorsa, büyütmek için hangi adımı atabileceğinizi birlikte konuşalım.
- Beklediğiniz gibi gitmiyorsa, mağazanızı birlikte gözden geçirelim: ürün seçimi, fiyat ve listeleme çoğu zaman en hızlı fark yaratan yerler.

Uygun olduğunuz bir gün ve saati bu maile yazmanız yeterli, sizi arayalım.

${ESCALATION}

${SIGN}`,
  },
  {
    key: "ay9",
    label: "9. ay · memnuniyet",
    draft: { name: "9. ay · memnuniyet", anchor: "baslangic", days: 270, audience: "hepsi" },
    subject: "Rexven'den memnun musunuz? İki soru",
    body: `Merhaba \${Contacts.First Name},

Birlikte dokuz ayı geride bıraktık. Size daha iyi hizmet verebilmek için iki kısa sorumuz var:

1. Rexven'i bir arkadaşınıza ne kadar önerirsiniz? (0 = hiç, 10 = kesinlikle)
2. Neyi daha iyi yapabiliriz, ya da şu an takıldığınız bir şey var mı?

Bu maile yanıt olarak yazmanız yeterli. Her yanıtı tek tek okuyor, gereken durumda sizi arıyoruz.

${ESCALATION}

${SIGN}`,
  },
  {
    key: "yenileme",
    label: "Yenileme · bitişe 1 ay",
    draft: { name: "Bitişe 1 ay · yenileme", anchor: "bitis", days: 30, audience: "hepsi" },
    subject: "Aboneliğiniz bir ay sonra sona eriyor",
    body: `Merhaba \${Contacts.First Name},

Rexven aboneliğiniz yaklaşık bir ay sonra sona eriyor. Kesintisiz devam edebilmeniz için şimdiden haber vermek istedik.

Size özel yenileme seçeneklerini iletmek için ekibimiz önümüzdeki günlerde sizi arayacak. Beklemek istemezseniz bu maile yanıt vermeniz yeterli.

Bu yıl içinde yaşadığınız bir sorun ya da eksik gördüğünüz bir şey varsa, yenilemeden önce bunu da konuşalım.

${ESCALATION}

${SIGN}`,
  },
];
