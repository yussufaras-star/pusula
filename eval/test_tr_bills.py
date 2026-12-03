from dataclasses import dataclass
from datetime import date
from decimal import Decimal as D

import httpx

from pusula.finance.providers import parasut, qnb
from pusula.finance.tr_bills import Bill, match, month_summary


@dataclass
class Tx:
    id: int
    booked_at: date
    amount: D
    currency: str = "TRY"
    counterparty: str | None = None
    description: str = ""


def bill(ext, day, gross, supplier="Örnek Yazılım Ltd. Şti.", source="qnb", **kw):
    net = (gross / D("1.2")).quantize(D("0.01"))
    return Bill(source, ext, ext, day, kw.pop("due", None), supplier, None, net, gross - net, gross, **kw)


def test_bire_bir_eslesme_unvan_ve_tarih_onceligi():
    b1 = bill("A1", date(2026, 11, 3), D("1200"))
    b2 = bill("A2", date(2026, 11, 20), D("1200"), supplier="Kırtasiye Dünyası A.Ş.")
    txs = [
        Tx(1, date(2026, 11, 22), D("-1200"), counterparty="KIRTASIYE DUNYASI AS"),
        Tx(2, date(2026, 11, 5), D("-1200"), counterparty="ORNEK YAZILIM"),
        Tx(3, date(2026, 11, 10), D("-999"), counterparty="Faturasız Kira"),
    ]
    matches, unbilled = match([b1, b2], txs)
    paid = {m.bill.external_id: m.tx_id for m in matches}
    assert paid == {"A1": 2, "A2": 1}
    assert [t.id for t in unbilled] == [3]


def test_pencere_disi_odeme_eslesmez():
    b = bill("B1", date(2026, 9, 1), D("500"))
    matches, unbilled = match([b], [Tx(9, date(2026, 11, 30), D("-500"))])
    assert matches[0].tx_id is None and len(unbilled) == 1


def test_ay_ozeti_kategori_kdv_odenmemis():
    p = bill("P1", date(2026, 11, 4), D("2400"), source="parasut", category="Yazılım", remaining=D("0"))
    q = bill("Q1", date(2026, 11, 15), D("600"))  # QNB: ödeme bankada görünmüyor
    acik = bill("P2", date(2026, 11, 25), D("1200"), source="parasut", category="Kira", remaining=D("1200"))
    matches, unbilled = match([p, q, acik], [Tx(5, date(2026, 11, 28), D("-300"), counterparty="Noter")])
    s = month_summary(matches, unbilled, date(2026, 11, 1), date(2026, 11, 30))
    assert s["faturalar"] == 3 and s["kaynak"] == {"parasut": 2, "qnb": 1}
    assert s["net"] == D("2000.00") + D("500.00") + D("1000.00")
    assert s["odenmemis"] == D("600") + D("1200") and s["odenmemis_adet"] == 2
    assert s["kategoriler"][0]["ad"] == "Yazılım"
    assert s["faturasiz_odeme"][0]["kime"] == "Noter"


# --- sağlayıcı ayrıştırıcıları (uydurma yanıtlar) ---------------------------------------------


def test_parasut_faturasi_ayrisir_iade_eksi_iptal_atlanir():
    included = {("item_categories", "7"): {"name": "Yazılım"}}
    item = {
        "id": "11",
        "attributes": {"item_type": "purchase_bill", "issue_date": "2026-11-04", "due_date": "2026-11-20",
                       "invoice_no": "ABC2026", "currency": "TRL", "net_total": "1000.0", "total_vat": "200.0",
                       "gross_total": "1200.0", "remaining": "0.0"},
        "relationships": {"category": {"data": {"id": "7", "type": "item_categories"}}},
    }
    b = parasut.parse(item, included, {"name": "Örnek Bulut A.Ş.", "tax_number": "1234567890"})
    assert (b.currency, b.category, b.supplier, b.net, b.vat, b.gross) == ("TRY", "Yazılım", "Örnek Bulut A.Ş.", D("1000.0"), D("200.0"), D("1200.0"))
    refund = parasut.parse({**item, "attributes": {**item["attributes"], "item_type": "refund"}}, included, {})
    assert refund.gross == D("-1200.0")
    assert parasut.parse({**item, "attributes": {**item["attributes"], "item_type": "cancelled"}}, included, {}) is None
    # net_total KDV'li gelirse brütten KDV düşülür.
    gross_net = parasut.parse({**item, "attributes": {**item["attributes"], "net_total": "1200.0"}}, included, {})
    assert gross_net.net == D("1000.0")


def test_qnb_soap_listesi_ve_tutarlari_birlesir(monkeypatch):
    monkeypatch.setenv("QNB_USER", "u")
    monkeypatch.setenv("QNB_PASSWORD", "p<&")
    monkeypatch.setenv("QNB_VKN", "1111111111")
    monkeypatch.setenv("QNB_ERP_CODE", "ERP1")
    ns = 'xmlns:S="http://schemas.xmlsoap.org/soap/envelope/" xmlns:ns2="http://service.connector.uut.cs.com.tr/"'
    liste = (f'<S:Envelope {ns}><S:Body><ns2:gelenBelgeleriListeleExtResponse><return>'
             '<belgeNo>QNB2026000001</belgeNo><belgeTarihi>20261105</belgeTarihi><ettn>e-1</ettn>'
             '<gonderenVknTckn>2222222222</gonderenVknTckn><saticiUnvan>Örnek Kargo Ltd</saticiUnvan>'
             '<odenecekTutar>1200.00</odenecekTutar><odenecekTutarDovizCinsi>TRY</odenecekTutarDovizCinsi>'
             '</return></ns2:gelenBelgeleriListeleExtResponse></S:Body></S:Envelope>')
    tutar = (f'<S:Envelope {ns}><S:Body><ns2:r><return><ettn>e-1</ettn><kdvToplamTutari>200.00</kdvToplamTutari>'
             '<malHizmetToplamTutari>1000.00</malHizmetToplamTutari><odenecekTutar>1200.00</odenecekTutar></return>'
             '</ns2:r></S:Body></S:Envelope>')
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = request.content.decode()
        sent.append(body)
        return httpx.Response(200, text=liste if "gelenBelgeleriListeleExt" in body else tutar)

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        bills = qnb.incoming(http, date(2026, 11, 1), date(2026, 11, 30))
    assert len(bills) == 1
    b = bills[0]
    assert (b.supplier, b.net, b.vat, b.gross, b.issue_date) == ("Örnek Kargo Ltd", D("1000.00"), D("200.00"), D("1200.00"), date(2026, 11, 5))
    assert "p&lt;&amp;" in sent[0] and "<onayDurum>HEPSI</onayDurum>" in sent[-1]


def test_qnb_hata_mesaji_iletilir(monkeypatch):
    for k in ("QNB_USER", "QNB_PASSWORD", "QNB_VKN", "QNB_ERP_CODE"):
        monkeypatch.setenv(k, "x")
    fault = ('<S:Envelope xmlns:S="http://schemas.xmlsoap.org/soap/envelope/"><S:Body><S:Fault>'
             '<faultstring>Kullanici dogrulanamadi</faultstring></S:Fault></S:Body></S:Envelope>')
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500, text=fault))) as http:
        try:
            qnb._list(http, date(2026, 11, 1), date(2026, 11, 30))
        except Exception as exc:
            assert "dogrulanamadi" in str(exc)
        else:
            raise AssertionError("hata beklenirdi")
