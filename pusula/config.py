"""Pusula yapılandırması.

Ortam değişkenlerinden okunan ayarların tek giriş noktası.

ORG_ID: hangi organizasyonun verisi üzerinde çalışıldığı. Çok
kiracılılık bugün kurulmuyor; değerin tek yerden okunması, ileride
başka satış operasyonlarının aynı kod tabanıyla çalışabilmesi için.

PUSULA_PANEL_URL: Cliq bildirimlerindeki panel bağlantısı. Ana adres
pusula.rexven.com (8 Aralık). Ortamda eski yansı adresi kalmışsa (*.vercel.app,
*.netlify.app, github.io kapısı) yok sayılır: yalnız rexven.com alan adı ve yerel
geliştirme adresi kabul edilir; ekip her bağlantıda kendi alan adını görsün.
"""

import os
from urllib.parse import urlparse

_DEFAULT_ORG_ID = "rexven"
DEFAULT_PANEL_URL = "https://pusula.rexven.com"


def get_org_id() -> str:
    """Aktif organizasyon kimliği. ORG_ID tanımlı değilse 'rexven'."""
    return os.environ.get("ORG_ID", _DEFAULT_ORG_ID)


def panel_url() -> str:
    """Panel kök adresi (sonda / yok)."""
    value = os.environ.get("PUSULA_PANEL_URL", "").strip().rstrip("/")
    host = urlparse(value).hostname or ""
    if host == "rexven.com" or host.endswith(".rexven.com") or host in ("localhost", "127.0.0.1"):
        return value
    return DEFAULT_PANEL_URL
