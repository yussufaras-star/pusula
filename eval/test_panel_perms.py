import pytest
from fastapi.testclient import TestClient

from pusula import panel_passwords as pp
from pusula import panel_perms as perms
from pusula.panel_auth import AuthUser
from pusula.web import app as web_app
from pusula.web import auth as web_auth
from pusula.web.auth import encode_session

SECRET = "test-session-secret-that-is-longer-than-32-characters"
MAIN = "yusuf.aras@rexven.com"
STAFF = "muhasebe@rexven.com"
OTHER = "mentor@rexven.com"


def test_effective_rolleri_acar():
    assert perms.effective("rep", None) == perms.REP_TABS
    assert "satis/ceo" not in perms.REP_TABS
    assert "satis/elde-tutma" not in perms.REP_TABS  # yönetici uçları
    assert perms.RETENTION_CALLS in perms.SALES and perms.RETENTION_CALLS not in perms.REP_TABS
    assert perms.effective("admin", ["*"]) == perms.EVERYTHING
    # Eski yönetici kaydı: tüm satış + kullanıcılar, finans listeye göre.
    legacy = perms.effective("admin", None)
    assert legacy == perms.SALES | {perms.USERS}
    assert perms.FINANCE <= perms.effective("admin", None, legacy_finance=True)
    custom = perms.effective("admin", ["finans/genel", "satis/canli", "kullanicilar"])
    assert custom == {"finans/genel", "satis/canli"}  # kullanıcı yönetimi özel yetkiyle verilmez


def test_clean_ve_can_grant():
    assert perms.clean(["finans/vergi", "*"]) == ["*"]
    assert perms.clean(["satis/pano", "finans/genel"]) == ["finans/genel", "satis/pano"]
    with pytest.raises(ValueError):
        perms.clean(["finans/yok"])
    with pytest.raises(ValueError):
        perms.clean([])
    assert perms.can_grant(perms.EVERYTHING, frozenset({"finans/personel"}))
    assert not perms.can_grant(perms.SALES | {perms.USERS}, frozenset({"finans/genel"}))


def test_finans_uclari_sekmeye_baglanir():
    assert perms.finance_tab_for("/api/finance/payroll/3") == "finans/personel"
    assert perms.finance_tab_for("/api/finance/compass/plan") == "finans/personel"
    assert perms.finance_tab_for("/api/finance/tax-settings/llc") == "finans/vergi"
    assert perms.finance_tab_for("/api/finance/snapshot-lines/4") == "finans/bilanco"
    assert perms.finance_tab_for("/api/finance-summary") == "finans/genel"
    assert perms.finance_tab_for("/api/finance/meta") is None
    assert perms.finance_tab_for("/api/live") is None


def _setup(monkeypatch, store):
    """store: e-posta → Stored; panel_passwords çağrıları belleğe yazılır."""
    monkeypatch.setattr(web_auth, "_access", {})
    monkeypatch.setenv("PUSULA_SESSION_SECRET", SECRET)
    monkeypatch.setenv("DATABASE_URL", "postgresql://test")
    monkeypatch.setenv("PUSULA_PASSWORDS_JSON", '{"x@rexven.com":"y"}')
    monkeypatch.delenv("PUSULA_FINANCE_EMAILS", raising=False)
    monkeypatch.setattr(pp, "lookup", lambda e: store.get(e))
    monkeypatch.setattr(web_app.panel_passwords, "person", lambda e: {"rep_id": "r9", "full_name": "Kişi", "category": "management"})

    def fake_access(email, role, chosen, *, by):
        store[email] = pp.Stored(None, False, None, role, True, tuple(chosen) if chosen is not None else None)

    def fake_grant(email, role, password, *, perms=None, by):
        store[email] = pp.Stored("h", True, None, role, True, tuple(perms) if perms is not None else None)

    monkeypatch.setattr(web_app.panel_passwords, "set_access", fake_access)
    monkeypatch.setattr(web_app.panel_passwords, "grant", fake_grant)


def _client(email, role="admin"):
    client = TestClient(web_app.app)
    client.cookies.set("pusula_session", encode_session(AuthUser(email, role, None, "Kişi")))
    return client


def test_ozel_yetki_maas_sekmesini_sunucuda_da_kapatir(monkeypatch):
    finance_but_payroll = [t for t in perms.FINANCE if t != "finans/personel"]
    store = {STAFF: pp.Stored("h", False, None, "admin", True, tuple(finance_but_payroll))}
    _setup(monkeypatch, store)
    client = _client(STAFF)
    me = client.get("/api/me").json()
    assert me["finance"] is True and "finans/personel" not in me["perms"]
    assert client.get("/api/finance/payroll").status_code == 403
    assert client.get("/api/finance/compass").status_code == 403
    # Satış sekmesi yok: satış verisi ve kullanıcı yönetimi kapalı.
    assert client.get("/api/live").status_code == 403
    assert client.get("/api/users").status_code == 403
    assert client.get("/api/ceo-summary").status_code == 403


def test_tam_yetki_veren_ve_alan(monkeypatch):
    store = {}
    _setup(monkeypatch, store)
    main = _client(MAIN)
    assert main.post("/api/users", json={"email": OTHER, "role": "admin", "perms": ["*"]}).status_code == 200
    assert store[OTHER].perms == ("*",)
    assert main.post("/api/users/access", json={"email": OTHER, "role": "admin", "perms": ["satis/canli", "finans/genel"]}).status_code == 200
    assert store[OTHER].perms == ("finans/genel", "satis/canli")
    assert main.post("/api/users/access", json={"email": OTHER, "role": "admin", "perms": ["finans/olmayan"]}).status_code == 400


def test_kimse_sahip_olmadigi_yetkiyi_veremez(monkeypatch):
    # Eski yönetici kaydı (finans listesi yok): satış + kullanıcılar.
    store = {STAFF: pp.Stored("h", False, None, "admin", True, None)}
    _setup(monkeypatch, store)
    legacy = _client(STAFF)
    assert legacy.post("/api/users", json={"email": OTHER, "role": "admin", "perms": ["finans/genel"]}).status_code == 403
    assert legacy.post("/api/users", json={"email": OTHER, "role": "admin", "perms": ["*"]}).status_code == 403
    assert legacy.post("/api/users", json={"email": OTHER, "role": "admin", "perms": ["satis/canli"]}).status_code == 200
    # Kendinden geniş yetkili birine dokunamaz.
    store[OTHER] = pp.Stored("h", False, None, "admin", True, ("*",))
    assert legacy.post("/api/users/remove", json={"email": OTHER}).status_code == 403
