"""QNB eSolutions e-Fatura connector (SOAP): Rexven TR'ye gelen e-faturalar.

Liste (gelenBelgeleriListeleExt) tedarikçi unvanı, VKN ve ödenecek tutarı verir; net ve KDV
tutar sorgusundan (gelenBelgeTutarBilgileriFaturaTarihineGoreSorgula) ETTN ile eklenir. Bir
çağrı en çok 100 belge döndürür: pencere 100'e ulaşırsa ikiye bölünür. e-Arşiv alış
faturaları bu kanaldan gelmez (Paraşüt'ten ya da elle).

Ortam: QNB_USER, QNB_PASSWORD, QNB_VKN (Rexven TR vergi no), QNB_ERP_CODE (QNB'nin verdiği
ERP kodu), isteğe bağlı QNB_CONNECTOR_URL (varsayılan canlı).
"""

from __future__ import annotations

import os
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from xml.sax.saxutils import escape

import httpx

from pusula.finance.providers.base import ProviderError
from pusula.finance.tr_bills import Bill

DEFAULT_URL = "https://connector.qnbesolutions.com.tr/connector/ws/connectorService"
NS = "http://service.connector.uut.cs.com.tr/"
WSSE = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd"
LIMIT = 100


def configured() -> bool:
    return all(os.environ.get(k) for k in ("QNB_USER", "QNB_PASSWORD", "QNB_VKN", "QNB_ERP_CODE"))


def _envelope(method: str, body: str) -> str:
    user, password = escape(os.environ["QNB_USER"]), escape(os.environ["QNB_PASSWORD"])
    return (
        '<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/"'
        f' xmlns:ser="{NS}"><soapenv:Header><wsse:Security xmlns:wsse="{WSSE}"><wsse:UsernameToken>'
        f"<wsse:Username>{user}</wsse:Username><wsse:Password>{password}</wsse:Password>"
        f"</wsse:UsernameToken></wsse:Security></soapenv:Header><soapenv:Body>"
        f"<ser:{method}>{body}</ser:{method}></soapenv:Body></soapenv:Envelope>"
    )


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _call(http: httpx.Client, method: str, body: str) -> list[dict[str, str]]:
    """SOAP çağrısı; her <return> düz sözlük (alt öğe adı → metin)."""
    r = http.post(
        os.environ.get("QNB_CONNECTOR_URL") or DEFAULT_URL,
        content=_envelope(method, body).encode("utf-8"),
        headers={"Content-Type": "text/xml; charset=utf-8", "SOAPAction": ""},
    )
    try:
        root = ET.fromstring(r.content)
    except ET.ParseError as exc:
        raise ProviderError(f"QNB {method}: yanıt okunamadı (HTTP {r.status_code})") from exc
    fault = next((el for el in root.iter() if _local(el.tag) == "faultstring"), None)
    if fault is not None:
        raise ProviderError(f"QNB {method}: {(fault.text or '').strip()[:160]}")
    if r.status_code != 200:
        raise ProviderError(f"QNB {method} başarısız (HTTP {r.status_code})")
    return [{_local(c.tag): (c.text or "").strip() for c in el} for el in root.iter() if _local(el.tag) == "return"]


def _stamp(d: date, end: bool = False) -> str:
    return d.strftime("%Y%m%d") + ("235959999" if end else "000000000")


def _list(http: httpx.Client, start: date, end: date) -> list[dict[str, str]]:
    body = (
        "<parametreler>"
        f"<vergiTcKimlikNo>{escape(os.environ['QNB_VKN'])}</vergiTcKimlikNo>"
        "<belgeTuru>FATURA</belgeTuru><donusTipiVersiyon>6.0</donusTipiVersiyon>"
        f"<erpKodu>{escape(os.environ['QNB_ERP_CODE'])}</erpKodu>"
        f"<faturaTarihiBaslangic>{_stamp(start)}</faturaTarihiBaslangic>"
        f"<faturaTarihiBitis>{_stamp(end, True)}</faturaTarihiBitis>"
        "<onayDurum>HEPSI</onayDurum>"
        "</parametreler>"
    )
    rows = _call(http, "gelenBelgeleriListeleExt", body)
    if len(rows) >= LIMIT and end > start:
        mid = start + (end - start) // 2
        return _list(http, start, mid) + _list(http, mid + timedelta(days=1), end)
    return rows


def _amounts(http: httpx.Client, start: date, end: date) -> dict[str, dict[str, str]]:
    """ETTN → tutar bilgileri. Tarih biçimi belgelenmemiş: önce 17 hane, boş dönerse YYYYMMDD."""
    vkn = escape(os.environ["QNB_VKN"])
    for fmt in (lambda d, e=False: _stamp(d, e), lambda d, e=False: d.strftime("%Y%m%d")):
        body = (
            f"<vergiTcKimlikNo>{vkn}</vergiTcKimlikNo><belgeTuru>FATURA</belgeTuru>"
            f"<baslangicFaturaTarihi>{fmt(start)}</baslangicFaturaTarihi>"
            f"<bitisFaturaTarihi>{fmt(end, True)}</bitisFaturaTarihi>"
        )
        try:
            rows = _call(http, "gelenBelgeTutarBilgileriFaturaTarihineGoreSorgula", body)
        except ProviderError:
            continue
        if rows:
            return {r["ettn"]: r for r in rows if r.get("ettn")}
    return {}


def _dec(text: str | None) -> Decimal:
    try:
        return Decimal((text or "0").replace(",", "."))
    except InvalidOperation:
        return Decimal("0")


def incoming(http: httpx.Client, start: date, end: date) -> list[Bill]:
    """Fatura tarihi start–end arasındaki gelen e-faturalar (aylık pencerelerle)."""
    out: list[Bill] = []
    cursor = start
    while cursor <= end:
        until = min(end, (cursor.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1))
        amounts = _amounts(http, cursor, until)
        out += [parse(row, amounts.get(row.get("ettn", ""), {})) for row in _list(http, cursor, until) if row.get("ettn")]
        cursor = until + timedelta(days=1)
    return out


def parse(row: dict[str, str], amount: dict[str, str]) -> Bill:
    payable = _dec(row.get("odenecekTutar") or amount.get("odenecekTutar"))
    vat = _dec(amount.get("kdvToplamTutari"))
    net = _dec(amount.get("malHizmetToplamTutari")) if amount else payable - vat
    currency = (row.get("odenecekTutarDovizCinsi") or amount.get("odenecekTutarDovizCinsi") or "TRY").upper()
    raw = row.get("belgeTarihi") or ""
    return Bill(
        source="qnb",
        external_id=row["ettn"],
        number=row.get("belgeNo") or row["ettn"],
        issue_date=date(int(raw[:4]), int(raw[4:6]), int(raw[6:8])),
        due_date=None,
        supplier=row.get("saticiUnvan") or "",
        tax_no=row.get("gonderenVknTckn") or amount.get("gondericiVkn"),
        net=net,
        vat=vat,
        gross=payable or net + vat,  # banka eşleşmesi ödenecek tutarla (tevkifat düşülmüş)
        currency="TRY" if currency in ("TL", "TRL") else currency,
    )
