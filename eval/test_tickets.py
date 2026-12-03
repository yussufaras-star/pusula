import base64
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from pusula import panel_passwords as pp
from pusula import tickets
from pusula.panel_auth import AuthUser
from pusula.web import auth as web_auth
from pusula.web import app as web_app
from pusula.web import tickets as web_tickets
from pusula.web.auth import encode_session

SECRET = "test-session-secret-that-is-longer-than-32-characters"
MAIN = "yusuf.aras@rexven.com"
REP = "temsilci@rexven.com"
OTHER = "baska@rexven.com"
NOW = datetime(2026, 12, 3, 9, 0, tzinfo=timezone.utc)


class FakeStore:
    """tickets modülünün veritabanı işlevleri bellekte."""

    def __init__(self):
        self.rows: dict[int, dict] = {}
        self.images: dict[int, tuple[bytes, str]] = {}
        self.sent: list[tuple[str, str]] = []

    def create_ticket(self, *, email, name, kind, priority, page, title, body, image=None, image_type=None):
        tid = len(self.rows) + 1
        self.rows[tid] = {
            "id": tid, "created_by": email.lower(), "created_name": name, "kind": kind, "priority": priority,
            "status": "yeni", "page": page, "title": title, "body": body, "has_image": image is not None,
            "created_at": NOW, "updated_at": NOW, "closed_at": None, "notes": 0, "last_staff": None, "history": [],
        }
        if image is not None:
            self.images[tid] = (image, image_type)
        return tid

    def get_ticket(self, tid):
        return dict(self.rows[tid]) if tid in self.rows else None

    def list_tickets(self, email):
        return [r for r in self.rows.values() if email is None or r["created_by"] == email]

    def get_image(self, tid):
        return self.images.get(tid)

    def add_note(self, tid, *, email, name, staff, body, status=None, priority=None):
        row = self.rows[tid]
        changed = status if status and status != row["status"] else None
        row["history"].append({"author": email, "staff": staff, "body": body, "status": changed})
        row["status"] = changed or row["status"]
        row["priority"] = priority or row["priority"]

    def notify(self, ticket, event, to, *, by=None, note=None):
        self.sent.append((event, to))


def _setup(monkeypatch, store_users=None):
    monkeypatch.setattr(web_auth, "_access", {})
    monkeypatch.setenv("PUSULA_SESSION_SECRET", SECRET)
    monkeypatch.setenv("DATABASE_URL", "postgresql://test")
    users = store_users or {}
    monkeypatch.setattr(pp, "lookup", lambda e: users.get(e))
    fake = FakeStore()
    for name in ("create_ticket", "get_ticket", "list_tickets", "get_image", "add_note", "notify"):
        monkeypatch.setattr(tickets, name, getattr(fake, name))
    return fake


def _client(email, role="admin", rep_id=None):
    client = TestClient(web_app.app)
    client.cookies.set("pusula_session", encode_session(AuthUser(email, role, rep_id, "Kişi")))
    return client


def test_temsilci_talep_acar_ve_yalniz_kendininkini_gorur(monkeypatch):
    fake = _setup(monkeypatch)
    rep = _client(REP, "rep", "r1")
    png = base64.b64encode(b"\x89PNG fake").decode()
    out = rep.post(
        "/api/tickets",
        json={"title": "Canlı boş", "body": "Süreler gelmiyor", "page": "Canlı", "image": {"type": "image/png", "data": png}},
    )
    assert out.status_code == 200
    tid = out.json()["id"]
    # Bana yeni talep, sahibine "alındı".
    assert fake.sent == [("yeni", MAIN), ("alindi", REP)]
    assert rep.get(f"/api/tickets/{tid}/image").content == b"\x89PNG fake"
    fake.create_ticket(email=OTHER, name="B", kind="istek", priority="normal", page=None, title="Başka", body="x")
    body = rep.get("/api/tickets").json()
    assert body["staff"] is False and [t["id"] for t in body["tickets"]] == [tid]
    # Başkasının talebi görünmez, durumu temsilci değiştiremez.
    assert rep.get("/api/tickets/2").status_code == 404
    assert rep.post(f"/api/tickets/{tid}/notes", json={"status": "cozuldu"}).status_code == 403


def test_yonetici_durum_degistirir_sahibine_bildirim_gider(monkeypatch):
    fake = _setup(monkeypatch)
    tid = fake.create_ticket(email=REP, name="T", kind="hata", priority="normal", page=None, title="Hata", body="x")
    main = _client(MAIN)
    assert main.get("/api/tickets").json()["staff"] is True
    out = main.post(f"/api/tickets/{tid}/notes", json={"status": "cozuldu", "body": "Düzeltildi"})
    assert out.status_code == 200 and out.json()["status"] == "cozuldu"
    assert fake.sent == [("durum", REP)]
    # Yalnız yanıt: sahibine yanıt bildirimi.
    main.post(f"/api/tickets/{tid}/notes", json={"body": "Tekrar olursa yazın"})
    assert fake.sent[-1] == ("yanit", REP)
    # Sahibin yanıtı yöneticiye gider.
    _client(REP, "rep", "r1").post(f"/api/tickets/{tid}/notes", json={"body": "Teşekkürler"})
    assert fake.sent[-1] == ("yanit", MAIN)


def test_gecersiz_girdi_reddedilir(monkeypatch):
    _setup(monkeypatch)
    rep = _client(REP, "rep", "r1")
    assert rep.post("/api/tickets", json={"title": "ab", "body": "kısa"}).status_code == 422
    bad = {"title": "Başlık", "body": "Açıklama", "image": {"type": "application/pdf", "data": "AAAA"}}
    assert rep.post("/api/tickets", json=bad).status_code == 400
    assert TestClient(web_app.app).get("/api/tickets").status_code == 401


def test_bildirim_metni():
    t = {"id": 7, "title": "Rapor açılmıyor", "kind": "hata", "priority": "yuksek", "page": "Raporlar",
         "body": "Ekran\n boş", "created_by": REP, "status": "cozuldu"}
    text = tickets.notify_text(t, "yeni", "Ayşe", None, "https://panel.example")
    assert "*Yeni hata bildirimi* · #7 Rapor açılmıyor" in text
    assert "Sekme: Raporlar" in text and "Ekran boş" in text and "/#/destek" in text
    assert "Talebin çözüldü" in tickets.notify_text(t, "durum", None, "tamam", "")


def test_asamalar_ilerler_sahibi_cozulmeyi_geri_acar(monkeypatch):
    fake = _setup(monkeypatch)
    tid = fake.create_ticket(email=REP, name="T", kind="hata", priority="normal", page=None, title="Hata", body="x")
    main, rep = _client(MAIN), _client(REP, "rep", "r1")
    for stage in ("inceleniyor", "calisiliyor", "cozuldu"):
        assert main.post(f"/api/tickets/{tid}/notes", json={"status": stage, "body": f"{stage} notu"}).json()["status"] == stage
    assert fake.sent == [("durum", REP)] * 3
    # Sahibi yalnız çözülen talebi yeniden açabilir; başka aşamaya geçiremez.
    assert rep.post(f"/api/tickets/{tid}/notes", json={"status": "calisiliyor"}).status_code == 403
    out = rep.post(f"/api/tickets/{tid}/notes", json={"status": "inceleniyor", "body": "Hâlâ oluyor"})
    assert out.status_code == 200 and out.json()["status"] == "inceleniyor"
    assert fake.sent[-1] == ("tekrar", MAIN)
    assert rep.post(f"/api/tickets/{tid}/notes", json={"status": "inceleniyor"}).status_code == 403


def test_asama_cizgisi_ve_mesajlari():
    assert tickets.progress("calisiliyor") == "✓ Alındı → ✓ İnceleniyor → ● Üzerinde çalışılıyor → ○ Çözüldü"
    assert tickets.progress("cozuldu").count("✓") == 4
    assert tickets.progress("reddedildi") == ""
    t = {"id": 3, "title": "Boş rapor", "kind": "hata", "priority": "normal", "page": None,
         "body": "x", "created_by": REP, "status": "calisiliyor"}
    text = tickets.notify_text(t, "durum", None, "Sorgu düzeltiliyor", "")
    assert "Talebin üzerinde çalışıyoruz" in text and "● Üzerinde çalışılıyor" in text
    assert "Not: Sorgu düzeltiliyor" in text
    assert "Sorun devam ediyor" in tickets.notify_text({**t, "status": "cozuldu"}, "durum", None, None, "")
    assert "Talebin alındı" in tickets.notify_text({**t, "status": "yeni"}, "alindi", None, None, "")
