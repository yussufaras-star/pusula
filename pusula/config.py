"""Pusula yapılandırması.

Ortam değişkenlerinden okunan ayarların tek giriş noktası.

ORG_ID: hangi organizasyonun verisi üzerinde çalışıldığı. Çok
kiracılılık bugün kurulmuyor; değerin tek yerden okunması, ileride
başka satış operasyonlarının aynı kod tabanıyla çalışabilmesi için.

PUSULA_PANEL_URL: Cliq bildirimlerindeki panel bağlantısı. Ana adres
pusula.rexven.com (8 Aralık); ortamda eski *.vercel.app adresi kalmışsa yok
sayılır (bazı ağlarda vercel.app engelli, kullanıcı kendi alan adını görsün).
"""

import os

_DEFAULT_ORG_ID = "rexven"
DEFAULT_PANEL_URL = "https://pusula.rexven.com"


def get_org_id() -> str:
    """Aktif organizasyon kimliği. ORG_ID tanımlı değilse 'rexven'."""
    return os.environ.get("ORG_ID", _DEFAULT_ORG_ID)


def panel_url() -> str:
    """Panel kök adresi (sonda / yok)."""
    value = os.environ.get("PUSULA_PANEL_URL", "").strip().rstrip("/")
    if not value or value.endswith(".vercel.app"):
        return DEFAULT_PANEL_URL
    return value
