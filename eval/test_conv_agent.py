"""Görüşme analizi asistanı: alıntı denetimi, temsilci ve yönetici mesajları, API kapısı."""

from datetime import datetime, timedelta

from pusula import conv_agent as ca
from pusula.metrics import TZ

T0 = datetime(2026, 12, 14, 11, 5, tzinfo=TZ)
PROMPT = "Tür: Telefon görüşmesi\n<transkript>\nTemsilci: Merhaba, Rexven'den arıyorum. Müsait misiniz?\nMüşteri: Evet, dinliyorum.\n</transkript>"


def analysis(**over):
    base = {
        "analiz_edilebilir": True,
        "ozet": "Keşif görüşmesi; demo sözü alındı.",
        "sonar": [{"kod": "B01", "puan": 4, "alinti": "Rexven'den arıyorum"}, {"kod": "B29", "puan": 1}],
        "guclu": [{"kod": "B01", "madde": "Açılışta kendini net tanıttın.", "alinti": "Rexven'den arıyorum"}],
        "gelisim": [{"kod": "B29", "madde": "Demo için gün ve saat al.", "alinti": ""}],
        "sonraki_adim": {"var": True, "tarih_net": False, "aciklama": "Demo daveti gönderilecek."},
        "riskler": [],
    }
    base.update(over)
    return base


def item(**over):
    base = {"id": 9, "kind": "call", "customer": "Ayşe Y.", "occurred_at": T0, "duration_sec": 330,
            "rep_name": "Temsilci A", "analysis": analysis(), "meta": {}}
    base.update(over)
    return base


def test_quote_errors_ignore_punctuation_and_split_parts() -> None:
    assert ca.quote_errors({"sonar": [{"alinti": "rexven'den arıyorum!"}]}, PROMPT) == []
    assert ca.quote_errors({"x": {"alinti": "Müsait misiniz → Evet, dinliyorum"}}, PROMPT) == []
    assert ca.quote_errors({"x": {"alinti": "Merhaba ... Müsait misiniz"}}, PROMPT) == []
    bad = ca.quote_errors({"guclu": [{"alinti": "Size özel indirim var"}]}, PROMPT)
    assert len(bad) == 1 and bad[0].startswith("/guclu[0]/alinti")
    # Tür satırı transkript değildir.
    assert ca.quote_errors({"x": {"alinti": "Telefon görüşmesi"}}, PROMPT)


def test_schema_errors_reports_missing_and_enum() -> None:
    errors = ca.schema_errors({"analiz_edilebilir": True, "tur": "sohbet"})
    assert any(e.startswith("/tur: 'sohbet' izinli değil") for e in errors)
    assert any(e.endswith("/sonar: eksik") for e in errors)


def test_score_and_invite_text() -> None:
    assert ca.score(analysis()) == 2.5
    low = item(id=5, customer="Mehmet K.", analysis=analysis(sonar=[{"kod": "B01", "puan": 1}]))
    text = ca.invite_text([item(rep_id="r1"), low], "https://pusula.rexven.com", unseen=3)
    lines = text.splitlines()
    assert lines[0] == "🎧 2 yeni görüşme analizin hazır · ortalama 1,8 (hedef 4)"
    assert lines[1] == "En çok gelişim fırsatı olan: Mehmet K. ile 14.12 11:05 görüşmen (1,0)"
    assert lines[2] == "[Pusula'da aç](https://pusula.rexven.com/#/gorusmeler?g=5)"
    assert lines[3] == "Henüz açmadığın 3 analiz daha var."
    # Ayrıntı (güçlü yan, gelişim maddesi) Cliq'e girmez; panelde.
    assert "Açılışta" not in text and "Demo" not in text
    one = ca.invite_text([item(kind="meeting")], "u")
    assert one.splitlines()[1] == "Ayşe Y. ile 14.12 11:05 toplantın (2,5)"


def test_summary_flags_low_scores_and_risks() -> None:
    low = item(id=1, rep_name="B", analysis=analysis(sonar=[{"kod": "B01", "puan": 1}]))
    risky = item(id=2, rep_name="A", analysis=analysis(riskler=[{"tip": "baski", "aciklama": "Fiyatta baskı", "alinti": ""}]))
    fine = item(id=3, rep_name="A", analysis=analysis(sonar=[{"kod": "B01", "puan": 4}]))
    skipped = item(id=4, analysis={"analiz_edilebilir": False})
    text = ca.summary_text([low, risky, fine, skipped], "u", sent=2)
    assert text.splitlines()[0] == "🎧 Görüşme analizi turu: 3 görüşme analiz edildi, 2 analiz temsilciye haber verildi."
    assert "Ortalama: A 3,2 (2) · B 1,0 (1)" in text
    flagged = [line for line in text.splitlines() if line.startswith("•")]
    assert len(flagged) == 2 and flagged[0].startswith("• B") and "risk: Fiyatta baskı" in flagged[1]
    assert ca.summary_text([skipped], "u", 0) is None
    seen = ca.summary_text([fine], "u", 1, [("A", 1, 4), ("B", 0, 2)])
    assert "Panelde açılan (son 7 gün): A 1/4 · B 0/2" in seen


class FakeConn:
    def __init__(self, row):
        self.row, self.updates = row, []

    def execute(self, sql, params=None):
        self.updates.append(params)
        return self

    def commit(self):
        pass


def test_notify_reps_one_message_per_rep_for_fresh_items(monkeypatch) -> None:
    from pusula import block_share

    sent = []
    monkeypatch.setattr(block_share, "post_cliq", lambda text, to: sent.append((to, text)) or ["1"])
    monkeypatch.setattr(block_share, "shadow_email", lambda: "")
    monkeypatch.setattr(ca, "_unseen", lambda conn, rep, ids: 0)
    a = dict(rep_id="r1", rep_email="a@rexven.com")
    items = [item(id=1, **a), item(id=2, **a), item(id=3, meta={"anlik": "x"}, **a),
             item(id=4, occurred_at=T0 - timedelta(days=3), **a),
             item(id=5, rep_id="r2", rep_email="b@rexven.com")]
    conn = FakeConn(None)
    assert ca.notify_reps(conn, items, now=T0 + timedelta(hours=2)) == 3
    assert [to for to, _ in sent] == ["a@rexven.com", "b@rexven.com"]
    assert sent[0][1].startswith("🎧 2 yeni görüşme analizin hazır")
    assert conn.updates[0][1] == [1, 2] and items[0]["meta"]["anlik"]
    # İkinci turda aynı kayıtlar yeniden gönderilmez.
    assert ca.notify_reps(conn, items, now=T0 + timedelta(hours=3)) == 0


def test_agent_api_requires_token(monkeypatch) -> None:
    from fastapi.testclient import TestClient

    from pusula.web import app as web_app

    monkeypatch.setattr(ca, "pending", lambda limit=None: [{"id": 1, "system": "system", "prompt": "p"}])
    monkeypatch.setenv("PUSULA_AGENT_TOKEN", "t")
    client = TestClient(web_app.app)
    assert client.get("/api/gorusme-ajani/bekleyen").status_code == 401
    ok = client.get("/api/gorusme-ajani/bekleyen?limit=5", headers={"Authorization": "Bearer t"})
    assert ok.status_code == 200 and ok.json()[0]["id"] == 1
    guide = client.get("/api/gorusme-ajani/talimat", headers={"Authorization": "Bearer t"}).json()
    assert set(guide) == {"system", "system_elde", "schema"}
