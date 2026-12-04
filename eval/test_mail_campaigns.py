"""Toplu mail: saf yardımcılar (gönderen seçimi, şablon listesi, Zoho gövdesi ve yanıtı)."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from pusula import panel_perms
from pusula.mail_campaigns import MailError, mail_body, pick_sender, send_result, template_rows

TZ = ZoneInfo("Europe/Istanbul")


def test_pick_sender_prefers_own_default_over_org_email() -> None:
    addresses = [
        {"user_name": "Rexven", "type": "org_email", "email": "info@x.com", "default": True},
        {"user_name": "Nihat", "type": "pop", "email": "nihat.alt@x.com"},
        {"user_name": "Nihat", "type": "primary", "email": "nihat@x.com", "default": True},
    ]
    assert pick_sender(addresses)["email"] == "nihat@x.com"
    with pytest.raises(MailError):
        pick_sender([{"type": "org_email", "email": "info@x.com"}])


def test_template_rows_hides_sign_and_puts_reco_first() -> None:
    raw = [
        {"id": 1, "name": "B", "subject": "s", "folder": {"name": "Public Email Templates"}},
        {"id": 2, "name": "İmza", "folder": {"name": "Zoho Sign"}},
        {"id": 3, "name": "Orta", "subject": "Dikkat", "folder": {"name": "Re-Co Paketler"}, "modified_time": "2026-11-20T10:00:00+03:00"},
    ]
    rows = template_rows(raw)
    assert [r["id"] for r in rows] == ["3", "1"]
    assert rows[0]["modified"] == "2026-11-20"


def test_mail_body_uses_template_and_schedule() -> None:
    camp = {"from_email": "nihat@x.com", "from_name": "Nihat", "template_id": "99", "subject": "Dikkat"}
    when = datetime(2026, 12, 8, 10, 0, tzinfo=TZ)
    item = mail_body(camp, "Ali", "ali@y.com", when)["data"][0]
    assert item["from"] == {"user_name": "Nihat", "email": "nihat@x.com"}
    assert item["to"] == [{"user_name": "Ali", "email": "ali@y.com"}]
    assert item["template"] == {"id": "99"} and item["subject"] == "Dikkat"
    assert item["scheduled_time"] == "2026-12-08T10:00:00+03:00"
    assert "scheduled_time" not in mail_body(camp, None, "ali@y.com", None)["data"][0]


def test_send_result_maps_zoho_codes() -> None:
    ok = {"data": [{"code": "SUCCESS", "message": "scheduled", "details": {"message_id": "m1"}, "status": "success"}]}
    assert send_result(200, ok) == ("teslim", "scheduled", "m1")
    assert send_result(400, {"data": [{"code": "NOT_ALLOWED", "message": "x"}]})[0] == "atlandi"
    assert send_result(403, {"code": "NO_PERMISSION", "message": "opt out"})[0] == "atlandi"
    status, detail, _ = send_result(400, {"data": [{"code": "LIMIT_EXCEEDED", "message": "100 per day"}]})
    assert status == "hata" and "LIMIT" in detail


def test_mail_tab_is_manager_only() -> None:
    assert "satis/elde-mail" in panel_perms.SALES
    assert "satis/elde-mail" not in panel_perms.REP_TABS
