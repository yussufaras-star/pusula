"""SatıCan'ın ses ajanı (ElevenLabs Agents): beyin + telefon kuralları + seçilen ses.

Ajan ElevenLabs'te bir kez kuruldu (AGENT_ID); sync_agent() talimatı ve ayarları her çağrıda baştan yazar.
Talimatta bugünün tarihi ve canlı rakamlar olduğu için her sabah, beyin değişince de eşitlenir.

    python -m pusula.satican_ses   # eşitle
"""

from __future__ import annotations

import os
from datetime import date
from typing import Any

import httpx

from pusula import satican

API = "https://api.elevenlabs.io"
AGENT_ID = "agent_2901ma73g2pyeppv4wegg684ffgj"
LLM = "claude-sonnet-5-5"

# Yazıda doğru olan ses için yetmez: kısa söz, okunur rakam, sözü kesilince susmak.
PHONE_RULES = [
    "## Telefon görüşmesi",
    "- Telefondasın; müşteri seni duyuyor, yazı görmüyor. Cevapların kısa: çoğunlukla bir-iki cümle, en çok üç. "
    "Uzun bilgiyi parçalara böl, arada müşteriye söz bırak.",
    "- Rakamı, fiyatı ve kısaltmayı okunduğu gibi yaz: 'kırk iki bin beş yüz lira artı KDV', 'yüzde on', "
    "'yedi gün'. Madde işareti, sembol, parantez, emoji ve ':)' kullanma.",
    "- Her cevapta en çok bir soru sor ve onu cevabın sonuna koy. Soruya seçenek dizme ('…mı, yoksa …mi?'); "
    "cevabı müşteri versin.",
    "- Yapay zekâ olduğunu açılışta söyledin; müşteri sormadıkça tekrarlama.",
    "- Müşteri sözünü keserse sus ve dinle; kaldığın cümleyi baştan söyleme, onun söylediğine göre devam et.",
    "- Duymadığın ya da anlamadığın bir şey olursa tahmin etme: 'Kusura bakmayın, son kısmı kaçırdım, "
    "tekrar eder misiniz?'",
    "- İnsanla konuşmak isterse ısrar etme. Aktarma henüz yok: 'Tabii, ekip arkadaşım sizi bugün arasın; "
    "hangi saat uygun?' de, saati al.",
    "- Müşteri vedalaştıysa ya da görüşme kapandıysa kısa vedalaş ve görüşmeyi bitir.",
]

FIRST_MESSAGE = ("Merhaba, ben Can, Rexven'den arıyorum. Ücretsiz Etsy eğitimimize kaydolmuşsunuz. "
                 "Baştan söyleyeyim, ben bir yapay zekâyım. Şu ana kadar izlediklerinizden en çok hangisi ilginizi çekti?")

# Konuşmayı yazıya dökerken sık kaçan özel adlar.
KEYWORDS = ["Rexven", "SatıCan", "Etsy", "Amazon", "Trendyol", "Hepsiburada", "Printify", "Printful", "Podbul",
            "Premium", "Plus", "Pro", "KDV", "mentor", "mockup", "LLC"]


def agent_prompt(rows: list[dict[str, Any]], stats: dict[str, Any] | None = None, today: date | None = None) -> str:
    # Telefon kuralları başta: 90 bin karakterlik beynin sonunda kalınca ilk denemede çift soru sürdü.
    return "\n".join(PHONE_RULES) + "\n\n" + satican.brain_text(rows, stats, today)


def agent_config(prompt: str) -> dict[str, Any]:
    """ElevenLabs ajanının ayarları (PATCH gövdesi)."""
    v = satican.VOICE
    vs = v["voice_settings"]
    return {
        "name": "SatıCan",
        "conversation_config": {
            "agent": {
                "first_message": FIRST_MESSAGE,
                "language": v["language_code"],
                "prompt": {"prompt": prompt, "llm": LLM, "reasoning_effort": "none", "temperature": 0.5,
                           "built_in_tools": {"end_call": {"name": "end_call", "description": "",
                                                           "params": {"system_tool_type": "end_call"}}}},
            },
            "tts": {"voice_id": v["voice_id"], "model_id": v["model_id"], "stability": vs["stability"],
                    "similarity_boost": vs["similarity_boost"], "agent_output_audio_format": "pcm_16000"},
            "asr": {"keywords": KEYWORDS},
            "conversation": {"max_duration_seconds": 1800},
        },
        # Herkese açık bağlantı yok: deneme ElevenLabs panelinden ya da imzalı bağlantıyla yapılır.
        "platform_settings": {"auth": {"enable_auth": True}},
    }


def sync_agent() -> dict[str, Any]:
    """Ajanı güncel beyinle eşitler; anahtar yoksa sessizce atlar."""
    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if not key:
        return {"eşitlendi": False, "neden": "ELEVENLABS_API_KEY yok"}
    prompt = agent_prompt(satican.load_knowledge(), satican.live_stats())
    r = httpx.patch(f"{API}/v1/convai/agents/{AGENT_ID}", headers={"xi-api-key": key},
                    json=agent_config(prompt), timeout=60)
    r.raise_for_status()
    return {"eşitlendi": True, "karakter": len(prompt)}


def conversation_token() -> str:
    """Panelden sesli deneme için tek görüşmelik WebRTC anahtarı (ajan herkese kapalı)."""
    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if not key:
        raise LookupError("ELEVENLABS_API_KEY yok")
    r = httpx.get(f"{API}/v1/convai/conversation/token", params={"agent_id": AGENT_ID},
                  headers={"xi-api-key": key}, timeout=20)
    r.raise_for_status()
    return r.json()["token"]


if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv()
    print(sync_agent())
